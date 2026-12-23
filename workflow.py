"""流程域：导师评审 → 管理员立项 → 中期执行 → 结题验收，以及全校数据看板。

状态机：
    pending_review --review(recommend)--> pending_approval --approve--> approved
                   --review(reject)----> returned          --reject---> rejected
    approved --final-submit--> final_submitted --final-review(pass)--> completed
                                              --final-review(return)-> approved
"""

from __future__ import annotations

import csv
import io
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from auth import login_required, role_required
from db import get_connection
from projects import (
    PROJECT_STATUS_LABELS,
    STATUS_COLORS,
    _audit,
    _current_user,
    _db,
    _discard_attachment,
    _forbidden,
    _load_project,
    _notify,
    _now,
    _prepare_attachment,
    _upload_dir,
    _write_attachment,
    can_view_project,
    evaluate_budget_health,
    is_project_member,
)

workflow_bp = Blueprint("workflow", __name__)

APPROVED_STATUSES = ("approved", "in_progress", "final_submitted", "completed")
REVIEW_DECISIONS = {"recommend": "pending_approval", "reject": "returned"}
APPROVAL_DECISIONS = {"approve": "approved", "reject": "rejected"}
WRITE_TX_BUSY_TIMEOUT_MS = 30000
WRITE_TX_BEGIN_RETRIES = 8


# ------------------------------------------------------------------ 小工具 --


def _notify_members(conn, project_id: int, title: str, content: str) -> None:
    rows = conn.execute(
        """
        SELECT user_id FROM project_members
        WHERE project_id = ? AND invite_status = 'accepted' AND user_id IS NOT NULL
        """,
        (project_id,),
    ).fetchall()
    for row in rows:
        _notify(conn, row["user_id"], title, content)


def _notify_admins(conn, title: str, content: str) -> None:
    for row in conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchall():
        _notify(conn, row["id"], title, content)


def _state_error(message: str):
    """状态不满足前置条件：返回 400 而不是静默成功。"""
    return (
        render_template("error.html", code=400, title="操作不被允许", message=message),
        400,
    )


def _budget_snapshot(conn, project_id: int, budget_total: float) -> tuple[float, float]:
    used = float(
        conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?",
            (project_id,),
        ).fetchone()[0]
    )
    used = round(used, 2)
    return used, round(float(budget_total) - used, 2)


@contextmanager
def _write_tx():
    """串行化业务写事务：BEGIN IMMEDIATE 获取写锁，正常提交，异常回滚。

    权限、审批/归档状态与余额校验均必须在事务内重新读取，避免并发请求
    在检查与写入之间穿插造成超支或已归档数据被改写。
    """
    conn = get_connection(current_app.config["DB_PATH"])
    try:
        conn.isolation_level = None
        conn.execute(f"PRAGMA busy_timeout = {WRITE_TX_BUSY_TIMEOUT_MS}")
        for attempt in range(WRITE_TX_BEGIN_RETRIES):
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                if "locked" not in message and "busy" not in message:
                    raise
                if attempt == WRITE_TX_BEGIN_RETRIES - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    finally:
        conn.close()


# ---------------------------------------------------------------- 导师评审 --


@workflow_bp.route("/reviews")
@role_required("teacher")
def review_list():
    with _db() as conn:
        pending = [
            dict(row)
            for row in conn.execute(
                """
                SELECT p.*, u.real_name AS leader_name, u.college AS leader_college,
                       b.name AS batch_name,
                       (SELECT COUNT(*) FROM project_members m
                        WHERE m.project_id = p.id AND m.invite_status IN ('accepted','pending')) AS member_count
                FROM projects p
                JOIN users u ON u.id = p.leader_id
                JOIN batches b ON b.id = p.batch_id
                WHERE p.status = 'pending_review'
                ORDER BY p.created_at ASC
                """
            ).fetchall()
        ]
        history = [
            dict(row)
            for row in conn.execute(
                """
                SELECT r.*, p.title AS project_title, u.real_name AS reviewer_name
                FROM reviews r
                JOIN projects p ON p.id = r.project_id
                JOIN users u ON u.id = r.reviewer_id
                ORDER BY r.id DESC LIMIT 50
                """
            ).fetchall()
        ]

    return render_template("workflow/reviews.html", pending=pending, history=history)


@workflow_bp.route("/projects/<int:pid>/review", methods=["POST"])
@role_required("teacher")
def submit_review(pid: int):
    decision = (request.form.get("decision") or "").strip()
    comment = (request.form.get("comment") or "").strip()
    score_raw = (request.form.get("score") or "").strip()

    with _write_tx() as conn:
        project = _load_project(conn, pid)
        reviewer = _current_user(conn)

        if project["status"] != "pending_review":
            return _state_error("只有「待评审」状态的项目可以评审，当前状态为：" + PROJECT_STATUS_LABELS.get(project["status"], project["status"]))

        try:
            score = int(score_raw)
        except (TypeError, ValueError):
            flash("评分必须是 0–100 的整数", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        if not 0 <= score <= 100:
            flash("评分必须是 0–100 的整数", "error")
            return redirect(url_for("projects.project_detail", pid=pid))
        if not comment:
            flash("评审意见不能为空", "error")
            return redirect(url_for("projects.project_detail", pid=pid))
        if decision not in REVIEW_DECISIONS:
            flash("请选择评审结论", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        new_status = REVIEW_DECISIONS[decision]
        conn.execute(
            """
            INSERT INTO reviews (project_id, reviewer_id, score, comment, decision, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (pid, reviewer["id"], score, comment, decision, _now()),
        )
        conn.execute(
            "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, _now(), pid),
        )
        _audit(
            conn,
            pid,
            reviewer["id"],
            "导师评审：" + ("推荐立项" if decision == "recommend" else "退回修改"),
            f"评分 {score} 分，意见：{comment}",
        )
        _notify_members(
            conn,
            pid,
            "项目评审结果已出",
            f"《{project['title']}》已由 {reviewer['real_name']} 完成评审："
            f"{score} 分，结论为「{'推荐立项' if decision == 'recommend' else '退回修改'}」。",
        )

    flash("评审已提交", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# -------------------------------------------------------------- 管理员立项 --


@workflow_bp.route("/projects/<int:pid>/approve", methods=["POST"])
@role_required("admin")
def approve_project(pid: int):
    decision = (request.form.get("decision") or "approve").strip()
    note = (request.form.get("note") or "").strip()

    with _write_tx() as conn:
        project = _load_project(conn, pid)
        admin = _current_user(conn)

        if project["status"] != "pending_approval":
            return _state_error(
                "只有「待立项审批」状态的项目可以审批，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )
        if decision not in APPROVAL_DECISIONS:
            flash("无效的审批结论", "error")
            return redirect(url_for("projects.project_detail", pid=pid))
        if decision == "reject" and not note:
            return _state_error(
                "「不予立项」必须填写拒绝理由，该理由会随站内通知发送给学生"
            )

        new_status = APPROVAL_DECISIONS[decision]
        conn.execute(
            "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, _now(), pid),
        )
        _audit(
            conn,
            pid,
            admin["id"],
            "管理员终审：" + ("批准立项" if decision == "approve" else "不予立项"),
            note or ("审批通过，准予立项" if decision == "approve" else "审批未通过"),
        )
        _notify_members(
            conn,
            pid,
            "立项审批结果已出",
            f"《{project['title']}》"
            + ("已获批准立项，可开始记录实施进度与经费支出。" if decision == "approve" else "未通过立项审批。")
            + (f" 审批备注：{note}" if note else ""),
        )

    flash("审批完成", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# ---------------------------------------------------------- 撤回误操作 --


@workflow_bp.route("/projects/<int:pid>/review/withdraw", methods=["POST"])
@role_required("teacher")
def withdraw_review(pid: int):
    """导师撤回评审：pending_approval / returned → pending_review。"""
    with _write_tx() as conn:
        project = _load_project(conn, pid)
        teacher = _current_user(conn)

        if project["status"] not in ("pending_approval", "returned"):
            return _state_error(
                "只有「待立项审批」或「已退回」状态可以撤回评审，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )

        latest_review = conn.execute(
            "SELECT reviewer_id FROM reviews WHERE project_id = ? ORDER BY id DESC LIMIT 1",
            (pid,),
        ).fetchone()
        if latest_review is not None and latest_review["reviewer_id"] != teacher["id"]:
            return _forbidden("仅原评审导师可撤回该评审结论")

        previous = PROJECT_STATUS_LABELS.get(project["status"], project["status"])
        conn.execute(
            "UPDATE projects SET status = 'pending_review', updated_at = ? WHERE id = ?",
            (_now(), pid),
        )
        _audit(
            conn,
            pid,
            teacher["id"],
            "导师撤回评审",
            f"{teacher['real_name']} 将项目从「{previous}」撤回为「待评审」，评审记录保留可复核",
        )
        _notify_members(
            conn,
            pid,
            "导师撤回了评审结论",
            f"《{project['title']}》的评审结论已被导师撤回，项目重新进入待评审状态。",
        )

    flash("已撤回评审，项目回到「待评审」", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


@workflow_bp.route("/projects/<int:pid>/approve/withdraw", methods=["POST"])
@role_required("admin")
def withdraw_approval(pid: int):
    """管理员撤回终审：approved（无经费、无结题）/ rejected → pending_approval。"""
    with _write_tx() as conn:
        project = _load_project(conn, pid)
        admin = _current_user(conn)

        if project["status"] not in ("approved", "rejected"):
            return _state_error(
                "只有「已立项」或「不予立项」状态可以撤回终审，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )

        if project["status"] == "approved":
            expense_count = conn.execute(
                "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)
            ).fetchone()[0]
            if expense_count:
                flash(
                    f"该项目已登记 {expense_count} 笔经费支出，不能撤回终审；"
                    "请先与项目负责人确认并清理经费台账。",
                    "error",
                )
                return redirect(url_for("projects.project_detail", pid=pid))
            if project["final_report_path"]:
                flash("该项目已提交结题报告，不能撤回终审。", "error")
                return redirect(url_for("projects.project_detail", pid=pid))

        previous = PROJECT_STATUS_LABELS.get(project["status"], project["status"])
        conn.execute(
            "UPDATE projects SET status = 'pending_approval', updated_at = ? WHERE id = ?",
            (_now(), pid),
        )
        _audit(
            conn,
            pid,
            admin["id"],
            "管理员撤回终审",
            f"{admin['real_name']} 将项目从「{previous}」撤回为「待立项审批」",
        )
        _notify_members(
            conn,
            pid,
            "立项结果已被撤回",
            f"《{project['title']}》的终审结果已被管理员撤回，项目回到「待立项审批」。",
        )

    flash("已撤回终审，项目回到「待立项审批」", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# ---------------------------------------------------------- 中期进度与经费 --


@workflow_bp.route("/projects/<int:pid>/progress", methods=["POST"])
@login_required
def add_progress(pid: int):
    stage_title = (request.form.get("stage_title") or "").strip()
    content = (request.form.get("content") or "").strip()

    with _write_tx() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)

        if not is_project_member(conn, project, user):
            return _forbidden("只有项目负责人与已加入的成员可以记录进度")
        if project["status"] != "approved":
            return _state_error(
                "仅「已立项」状态的项目可以记录进度，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )
        if not stage_title or not content:
            flash("阶段标题与进展内容都不能为空", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        conn.execute(
            """
            INSERT INTO progress_logs (project_id, author_id, stage_title, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, user["id"], stage_title, content, _now()),
        )
        _audit(conn, pid, user["id"], "记录进度", f"{stage_title}：{content[:60]}")

    flash("进度已记录", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


@workflow_bp.route("/projects/<int:pid>/expenses", methods=["POST"])
@login_required
def add_expense(pid: int):
    item_name = (request.form.get("item_name") or "").strip()
    receipt_note = (request.form.get("receipt_note") or "").strip()
    amount_raw = (request.form.get("amount") or "").strip()

    with _write_tx() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)

        if not is_project_member(conn, project, user):
            return _forbidden("只有项目负责人与已加入的成员可以登记经费")
        if project["status"] != "approved":
            return _state_error(
                "仅「已立项」状态的项目可以登记经费，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )

        if not item_name:
            flash("支出科目不能为空", "error")
            return redirect(url_for("projects.project_detail", pid=pid))
        try:
            amount = round(float(amount_raw), 2)
        except (TypeError, ValueError):
            flash("支出金额必须是数字", "error")
            return redirect(url_for("projects.project_detail", pid=pid))
        if amount <= 0:
            flash("支出金额必须大于 0", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        used, remaining = _budget_snapshot(conn, pid, project["budget_total"])
        if amount > remaining:
            over = round(amount - remaining, 2)
            flash(
                f"支出超出剩余经费：本次 ¥{amount:,.2f}，剩余仅 ¥{remaining:,.2f}，"
                f"超支 ¥{over:,.2f}，已拦截未入库。",
                "error",
            )
            return redirect(url_for("projects.project_detail", pid=pid))

        conn.execute(
            """
            INSERT INTO expenses (project_id, item_name, amount, receipt_note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, item_name, amount, receipt_note, _now()),
        )
        _audit(conn, pid, user["id"], "登记经费支出", f"{item_name}：¥{amount:,.2f}")

    flash(f"已登记支出 ¥{amount:,.2f}", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# ---------------------------------------------------------- 结题提交与验收 --


@workflow_bp.route("/projects/<int:pid>/final-submit", methods=["POST"])
@login_required
def submit_final(pid: int):
    new_path = None
    try:
        with _write_tx() as conn:
            project = _load_project(conn, pid)
            user = _current_user(conn)

            if project["leader_id"] != user["id"]:
                return _forbidden("只有项目负责人可以提交结题报告")
            if project["status"] != "approved":
                return _state_error(
                    "仅「已立项」状态的项目可以提交结题报告，当前状态为："
                    + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
                )

            upload = request.files.get("final_report")
            if upload is None or not (upload.filename or "").strip():
                flash("请选择要上传的结题报告文件", "error")
                return redirect(url_for("projects.project_detail", pid=pid))

            try:
                original, data, ext = _prepare_attachment(upload)
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("projects.project_detail", pid=pid))

            directory = _upload_dir()
            relative = _write_attachment(data, ext)
            new_path = os.path.join(directory, os.path.basename(relative))
            conn.execute(
                """
                UPDATE projects
                SET final_report_name = ?, final_report_path = ?, status = 'final_submitted', updated_at = ?
                WHERE id = ?
                """,
                (original, relative, _now(), pid),
            )
            _audit(conn, pid, user["id"], "提交结题报告", f"上传结题报告：{original}")
            _notify_admins(
                conn,
                "有待验收的结题项目",
                f"项目《{project['title']}》已提交结题报告，请前往项目详情页验收。",
            )
    except Exception as exc:
        # 只清理由本次请求独占创建且尚未提交的文件，保留退回前的报告。
        if new_path is not None:
            _discard_attachment(new_path)
        if not isinstance(exc, (OSError, sqlite3.Error)):
            raise
        current_app.logger.exception("项目 %s 的结题报告保存失败", pid)
        return render_template(
            "error.html", code=500, title="结题报告提交失败",
            message="本次提交未保存，请返回项目详情重新上传结题报告。",
        ), 500

    flash("结题报告已提交，等待管理员验收", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


@workflow_bp.route("/projects/<int:pid>/final-report")
@login_required
def download_final_report(pid: int):
    with _db() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)
        if not can_view_project(conn, project, user):
            return _forbidden("您无权下载该项目的结题报告")
        name = project["final_report_name"]
        relative = project["final_report_path"]

    if not relative:
        flash("该项目尚未提交结题报告", "warning")
        return redirect(url_for("projects.project_detail", pid=pid))

    path = os.path.join(_upload_dir(), os.path.basename(str(relative).replace("\\", "/")))
    if not os.path.exists(path):
        flash("结题报告文件已丢失，请联系项目负责人重新提交", "error")
        return redirect(url_for("projects.project_detail", pid=pid))

    return send_file(path, as_attachment=True, download_name=name or os.path.basename(path))


@workflow_bp.route("/projects/<int:pid>/final-review", methods=["POST"])
@role_required("admin")
def final_review(pid: int):
    decision = (request.form.get("decision") or "pass").strip()
    note = (request.form.get("note") or "").strip()

    with _write_tx() as conn:
        project = _load_project(conn, pid)
        admin = _current_user(conn)

        if project["status"] != "final_submitted":
            return _state_error(
                "只有「结题待验收」状态的项目可以验收，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )
        if decision not in ("pass", "return"):
            flash("无效的验收结论", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        new_status = "completed" if decision == "pass" else "approved"
        conn.execute(
            "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, _now(), pid),
        )
        _audit(
            conn,
            pid,
            admin["id"],
            "结题验收：" + ("通过并归档" if decision == "pass" else "退回补充"),
            note or ("结题材料齐全，准予结题" if decision == "pass" else "结题材料需补充完善"),
        )
        _notify_members(
            conn,
            pid,
            "结题验收结果已出",
            f"《{project['title']}》"
            + ("已通过结题验收并归档，项目转为只读。" if decision == "pass" else "的结题材料被退回，请补充后重新提交。")
            + (f" 验收备注：{note}" if note else ""),
        )

    flash("验收完成", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# ---------------------------------------------------------- 数据看板与导出 --


def _column_chart(items: list[dict], width: int = 520, height: int = 236) -> dict:
    """柱状图几何计算，含自适应刻度与水平参考线（零外部依赖）。"""
    pad_top, pad_bottom, pad_left, pad_right = 24, 42, 36, 20
    raw_peak = max([item["value"] for item in items] + [1])
    if raw_peak <= 2:
        ticks, step = 2, 1
    elif raw_peak <= 3:
        ticks, step = 3, 1
    else:
        ticks = 4
        step = max(1, (raw_peak + ticks - 1) // ticks)
    peak = step * ticks
    plot_h = height - pad_top - pad_bottom
    slot = (width - pad_left - pad_right) / max(1, len(items))
    bar_w = min(50.0, slot * 0.42)

    grid_lines = []
    for i in range(ticks + 1):
        val = i * step
        y = round(pad_top + plot_h - plot_h * val / peak, 1)
        grid_lines.append({"y": y, "label": str(val), "is_zero": i == 0})

    for index, item in enumerate(items):
        bar_h = plot_h * item["value"] / peak
        cx = pad_left + slot * index + slot / 2
        item.update(
            {
                "x": round(cx - bar_w / 2, 1),
                "y": round(pad_top + plot_h - bar_h, 1),
                "w": round(bar_w, 1),
                "h": round(max(bar_h, 2.0), 1),
                "cx": round(cx, 1),
                "label_y": height - pad_bottom + 22,
                "value_y": round(pad_top + plot_h - bar_h - 8, 1),
            }
        )

    return {
        "width": width,
        "height": height,
        "baseline": pad_top + plot_h,
        "left": pad_left,
        "right": width - pad_right,
        "grid_lines": grid_lines,
        "items": items,
    }


def _bar_rows(items: list[dict], width: int = 520, row_h: int = 20, gap: int = 16) -> dict:
    """横向占比条形图：按状态语义固定取色，按占总量真实比例绘制长度。"""
    label_w, value_w = 104, 78
    total_sum = sum(item["value"] for item in items) or 1
    usable = width - label_w - value_w

    for index, item in enumerate(items):
        pct = round(item["value"] / total_sum * 100)
        fill = item.get("fill") or STATUS_COLORS.get(item.get("status", ""), "#6B2190")
        item.update(
            {
                "y": index * (row_h + gap) + 12,
                "w": round(max(usable * item["value"] / total_sum, 4.0), 1),
                "row_h": row_h,
                "pct": pct,
                "fill": fill,
            }
        )

    return {
        "width": width,
        "height": max(len(items) * (row_h + gap) + 24, 120),
        "label_w": label_w,
        "usable": usable,
        "items": items,
    }


def _build_status_pipeline(status_counts: dict[str, int], total: int) -> tuple[list[dict], list[dict]]:
    """构造五阶段主流程管道轨道与异常分支，各节点状态色严格对齐列表胶囊。"""
    denom = total or 1
    active_exec = (
        status_counts.get("approved", 0)
        + status_counts.get("in_progress", 0)
        + status_counts.get("final_submitted", 0)
    )
    stages = [
        {
            "key": "draft",
            "label": "申报草稿",
            "count": status_counts.get("draft", 0),
            "pct": round(status_counts.get("draft", 0) / denom * 100),
            "status": "draft",
            "fill": STATUS_COLORS["draft"],
            "href": "/projects?status=draft",
            "detail": "待完善",
        },
        {
            "key": "pending_review",
            "label": "导师评审",
            "count": status_counts.get("pending_review", 0),
            "pct": round(status_counts.get("pending_review", 0) / denom * 100),
            "status": "pending_review",
            "fill": STATUS_COLORS["pending_review"],
            "href": "/projects?status=pending_review",
            "detail": "待评阅",
        },
        {
            "key": "pending_approval",
            "label": "学院终审",
            "count": status_counts.get("pending_approval", 0),
            "pct": round(status_counts.get("pending_approval", 0) / denom * 100),
            "status": "pending_approval",
            "fill": STATUS_COLORS["pending_approval"],
            "href": "/projects?status=pending_approval",
            "detail": "待终审",
        },
        {
            "key": "approved",
            "label": "中期执行",
            "count": active_exec,
            "pct": round(active_exec / denom * 100),
            "status": "approved",
            "fill": STATUS_COLORS["approved"],
            "href": "/projects?status=approved",
            "detail": "执行中",
        },
        {
            "key": "completed",
            "label": "结题归档",
            "count": status_counts.get("completed", 0),
            "pct": round(status_counts.get("completed", 0) / denom * 100),
            "status": "completed",
            "fill": STATUS_COLORS["completed"],
            "href": "/projects?status=completed",
            "detail": "已归档",
        },
    ]
    exceptions = [
        {
            "key": "returned",
            "label": PROJECT_STATUS_LABELS["returned"],
            "count": status_counts.get("returned", 0),
            "pct": round(status_counts.get("returned", 0) / denom * 100),
            "status": "returned",
            "fill": STATUS_COLORS["returned"],
            "href": "/projects?status=returned",
        },
        {
            "key": "rejected",
            "label": PROJECT_STATUS_LABELS["rejected"],
            "count": status_counts.get("rejected", 0),
            "pct": round(status_counts.get("rejected", 0) / denom * 100),
            "status": "rejected",
            "fill": STATUS_COLORS["rejected"],
            "href": "/projects?status=rejected",
        },
    ]
    return stages, exceptions


@workflow_bp.route("/admin/analytics")
@role_required("admin")
def analytics():
    with _db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        placeholders = ",".join("?" for _ in APPROVED_STATUSES)
        approved = conn.execute(
            f"SELECT COUNT(*) FROM projects WHERE status IN ({placeholders})", APPROVED_STATUSES
        ).fetchone()[0]
        completed = conn.execute(
            "SELECT COUNT(*) FROM projects WHERE status = 'completed'"
        ).fetchone()[0]
        budget_total = float(
            conn.execute(
                f"SELECT COALESCE(SUM(budget_total), 0) FROM projects WHERE status IN ({placeholders})",
                APPROVED_STATUSES,
            ).fetchone()[0]
        )
        used_total = float(
            conn.execute(
                f"""
                SELECT COALESCE(SUM(e.amount), 0) FROM expenses e
                JOIN projects p ON p.id = e.project_id
                WHERE p.status IN ({placeholders})
                """,
                APPROVED_STATUSES,
            ).fetchone()[0]
        )

        category_rows = conn.execute(
            "SELECT category, COUNT(*) AS c FROM projects GROUP BY category ORDER BY category"
        ).fetchall()
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM projects GROUP BY status"
        ).fetchall()
        college_rows = conn.execute(
            """
            SELECT u.college AS college,
                   COUNT(*) AS total,
                   SUM(CASE WHEN p.status IN ('approved','in_progress','final_submitted','completed')
                            THEN 1 ELSE 0 END) AS approved,
                   COALESCE(SUM(CASE WHEN p.status IN ('approved','in_progress','final_submitted','completed')
                                     THEN p.budget_total ELSE 0 END), 0) AS budget,
                   COALESCE((
                       SELECT SUM(e.amount) FROM expenses e
                       JOIN projects p2 ON p2.id = e.project_id
                       JOIN users u2 ON u2.id = p2.leader_id
                       WHERE u2.college = u.college
                         AND p2.status IN ('approved','in_progress','final_submitted','completed')
                   ), 0) AS used
            FROM projects p
            JOIN users u ON u.id = p.leader_id
            GROUP BY u.college
            ORDER BY total DESC, u.college
            """
        ).fetchall()

        active_monitor_rows = conn.execute(
            """
            SELECT p.id, p.title, p.status, p.budget_total,
                   COALESCE((SELECT SUM(e.amount) FROM expenses e WHERE e.project_id = p.id), 0) AS used,
                   (SELECT COUNT(*) FROM progress_logs g WHERE g.project_id = p.id) AS progress_count
            FROM projects p
            WHERE p.status IN ('approved', 'in_progress', 'final_submitted')
            ORDER BY p.id DESC
            """
        ).fetchall()

    budget_alerts = []
    for row in active_monitor_rows:
        total_b = float(row["budget_total"] or 0)
        used_b = float(row["used"] or 0)
        health = evaluate_budget_health(total_b, used_b, int(row["progress_count"] or 0), row["status"])
        if health["is_alert"]:
            budget_alerts.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "ratio": round(used_b / total_b * 100, 1) if total_b > 0 else 0.0,
                    "label": health["label"],
                    "tone": health["tone"],
                    "detail": health["detail"],
                }
            )

    category_items = [
        {"label": row["category"], "value": row["c"], "tone": tone}
        for row, tone in zip(category_rows, ("#1d63d6", "#0d8b8b", "#b7791f"))
    ]
    status_order = (
        "draft",
        "pending_review",
        "returned",
        "pending_approval",
        "rejected",
        "approved",
        "in_progress",
        "final_submitted",
        "completed",
    )
    status_counts = {row["status"]: row["c"] for row in status_rows}
    status_items = [
        {
            "status": st,
            "label": PROJECT_STATUS_LABELS.get(st, st),
            "value": status_counts[st],
            "fill": STATUS_COLORS.get(st, "#6B2190"),
        }
        for st in status_order
        if st in status_counts
    ]
    for row in status_rows:
        if row["status"] not in status_order:
            status_items.append(
                {
                    "status": row["status"],
                    "label": PROJECT_STATUS_LABELS.get(row["status"], row["status"]),
                    "value": row["c"],
                    "fill": STATUS_COLORS.get(row["status"], "#6B2190"),
                }
            )
    status_pipeline, status_exceptions = _build_status_pipeline(status_counts, total)

    colleges = []
    for row in college_rows:
        budget = float(row["budget"] or 0)
        used = float(row["used"] or 0)
        colleges.append(
            {
                "college": row["college"],
                "total": row["total"],
                "approved": row["approved"] or 0,
                "budget": round(budget, 2),
                "used": round(used, 2),
                "remaining": round(budget - used, 2),
                "rate": round(used / budget * 100, 1) if budget else 0.0,
            }
        )

    kpi = {
        "total": total,
        "approved": approved,
        "approve_rate": round(approved / total * 100, 1) if total else 0.0,
        "completed": completed,
        "budget": round(budget_total, 2),
        "used": round(used_total, 2),
        "remaining": round(budget_total - used_total, 2),
        "execution_rate": round(used_total / budget_total * 100, 1) if budget_total else 0.0,
    }

    return render_template(
        "admin/analytics.html",
        kpi=kpi,
        category_chart=_column_chart(category_items),
        status_chart=_bar_rows(status_items),
        status_pipeline=status_pipeline,
        status_exceptions=status_exceptions,
        colleges=colleges,
        budget_alerts=budget_alerts,
        generated_at=_now(),
    )


CSV_HEADER = [
    "项目ID", "所属批次", "项目名称", "项目类别", "负责人", "负责人学号",
    "所属学院", "团队人数", "当前状态", "批准预算(元)", "已用经费(元)",
    "剩余经费(元)", "最新评审分", "创建时间",
]


@workflow_bp.route("/admin/analytics/export.csv")
@role_required("admin")
def export_csv():
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT p.id, b.name AS batch_name, p.title, p.category,
                   u.real_name AS leader_name, u.student_id, u.college,
                   p.status, p.budget_total, p.created_at,
                   (SELECT COUNT(*) FROM project_members m
                    WHERE m.project_id = p.id AND m.invite_status IN ('accepted','pending')) AS member_count,
                   (SELECT COALESCE(SUM(e.amount), 0) FROM expenses e
                    WHERE e.project_id = p.id) AS used,
                   (SELECT r.score FROM reviews r
                    WHERE r.project_id = p.id ORDER BY r.id DESC LIMIT 1) AS last_score
            FROM projects p
            JOIN users u ON u.id = p.leader_id
            JOIN batches b ON b.id = p.batch_id
            ORDER BY p.id
            """
        ).fetchall()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    for row in rows:
        budget = round(float(row["budget_total"] or 0), 2)
        used = round(float(row["used"] or 0), 2)
        writer.writerow(
            [
                row["id"],
                row["batch_name"],
                row["title"],
                row["category"],
                row["leader_name"],
                row["student_id"] or "",
                row["college"],
                row["member_count"],
                PROJECT_STATUS_LABELS.get(row["status"], row["status"]),
                f"{budget:.2f}",
                f"{used:.2f}",
                f"{round(budget - used, 2):.2f}",
                row["last_score"] if row["last_score"] is not None else "",
                row["created_at"],
            ]
        )

    payload = "\ufeff" + buffer.getvalue()
    response = Response(payload, mimetype="text/csv")
    response.headers["Content-Type"] = "text/csv; charset=utf-8-sig"
    response.headers["Content-Disposition"] = (
        "attachment; filename=projects_analytics.csv"
    )
    return response
