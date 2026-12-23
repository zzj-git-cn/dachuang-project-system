"""项目申报与协作模块。

覆盖第 3 步的全部能力：
    * 申报书模板下载（.docx）
    * 管理员批次管理
    * 学生项目创建 / 编辑 / 提交评审（含附件校验与 UUID 落盘）
    * 项目列表、详情、5 步进度条、附件下载
    * 站内组队邀请、通知中心与邀请响应
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime

from flask import (
    Blueprint,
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

projects_bp = Blueprint("projects", __name__)

TEMPLATE_FILENAME = "大学生创新创业项目申报书模板.docx"
TEMPLATE_MIMETYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)

ALLOWED_ATTACHMENT_EXT = {".pdf", ".docx", ".png", ".jpg"}
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MIN_SUMMARY_LENGTH = 50
MEMBER_LIMIT = 5
INVITATION_LOCKED = ("completed", "rejected")
APPROVED_STATUSES = ("approved", "in_progress", "final_submitted", "completed")
STUDENT_SCOPE = """(p.leader_id = ? OR p.id IN (
    SELECT project_id FROM project_members WHERE user_id = ? AND invite_status = 'accepted'
))"""

PROJECT_CATEGORIES = ("创新训练项目", "创业训练项目", "创业实践项目")
EDITABLE_STATUS = ("draft", "returned")

PROJECT_STATUS_LABELS = {
    "draft": "草稿",
    "pending_review": "待评审",
    "pending_approval": "待立项审批",
    "approved": "已立项",
    "rejected": "不予立项",
    "returned": "已退回",
    "in_progress": "进行中",
    "final_submitted": "结题待验收",
    "completed": "已结题",
}

# 全站唯一状态语义色表（与 static/css/style.css .status-* 胶囊严格一一对应）
STATUS_COLORS = {
    "draft": "#4B5563",
    "pending_review": "#9A5B0F",
    "pending_approval": "#6B2190",
    "approved": "#157347",
    "in_progress": "#1B5CE6",
    "final_submitted": "#3730A3",
    "completed": "#334155",
    "returned": "#B54724",
    "rejected": "#B82E26",
}

PROJECT_LIST_PAGE_SIZE = 10
PROJECT_SORT_OPTIONS = (
    ("updated_desc", "最近更新优先", "p.updated_at DESC, p.id DESC"),
    ("updated_asc", "最早更新优先", "p.updated_at ASC, p.id ASC"),
    ("budget_desc", "申请经费从高到低", "p.budget_total DESC, p.id DESC"),
    ("budget_asc", "申请经费从低到高", "p.budget_total ASC, p.id ASC"),
    ("created_desc", "最新申报优先", "p.created_at DESC, p.id DESC"),
)
PROJECT_SORT_SQL = {key: clause for key, _, clause in PROJECT_SORT_OPTIONS}

STEP_LABELS = ("申报提交", "导师评审", "立项审批", "中期实施", "结题归档")
STATUS_TO_STEP = {
    "draft": 0,
    "pending_review": 1,
    "returned": 1,
    "pending_approval": 2,
    "rejected": 2,
    "approved": 3,
    "in_progress": 3,
    "final_submitted": 4,
    "completed": 5,
}
ERROR_STEP = {"returned": 1, "rejected": 2}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def _db():
    conn = get_connection(current_app.config["DB_PATH"])
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _forbidden(message: str = "您没有权限执行该操作"):
    accept = request.accept_mimetypes
    if request.path.startswith("/api/") or (accept.accept_json and not accept.accept_html):
        return jsonify({"ok": False, "error": message}), 403
    return render_template("error.html", code=403, title="权限不足", message=message), 403


def _bad_request(message: str):
    """状态不满足前置条件：返回 400 而不是静默成功。"""
    return (
        render_template("error.html", code=400, title="操作不被允许", message=message),
        400,
    )


def _current_user(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        "SELECT * FROM users WHERE id = ?", (session.get("user_id"),)
    ).fetchone()
    return dict(row) if row else None


def _notify(conn: sqlite3.Connection, user_id: int, title: str, content: str) -> None:
    conn.execute(
        "INSERT INTO notifications (user_id, title, content, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
        (user_id, title, content, _now()),
    )


def _audit(conn: sqlite3.Connection, project_id: int, operator_id: int, action: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit_logs (project_id, operator_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (project_id, operator_id, action, detail, _now()),
    )


def _load_project(conn: sqlite3.Connection, pid: int) -> dict:
    row = conn.execute(
        """
        SELECT p.*, u.real_name AS leader_name, u.college AS leader_college,
               u.student_id AS leader_student_id, b.name AS batch_name,
               b.max_budget AS batch_max_budget, b.is_active AS batch_is_active
        FROM projects p
        JOIN users u ON u.id = p.leader_id
        JOIN batches b ON b.id = p.batch_id
        WHERE p.id = ?
        """,
        (pid,),
    ).fetchone()
    if row is None:
        abort(404)
    return dict(row)


def can_view_project(conn: sqlite3.Connection, project: dict, user: dict) -> bool:
    """导师与管理员可看全部；其余人须为负责人或已受邀/已加入成员。"""
    if user["role"] in ("teacher", "admin"):
        return True
    if project["leader_id"] == user["id"]:
        return True
    return (
        conn.execute(
            """
            SELECT 1 FROM project_members
            WHERE project_id = ? AND user_id = ? AND (invite_status = 'accepted'
                OR (invite_status = 'pending' AND ? NOT IN (?, ?)))
            """,
            (project["id"], user["id"], project["status"], *INVITATION_LOCKED),
        ).fetchone()
        is not None
    )


def is_project_member(conn: sqlite3.Connection, project: dict, user: dict) -> bool:
    """负责人或已完成确认（accepted）的成员。"""
    if project["leader_id"] == user["id"]:
        return True
    return (
        conn.execute(
            """
            SELECT 1 FROM project_members
            WHERE project_id = ? AND user_id = ? AND invite_status = 'accepted'
            """,
            (project["id"], user["id"]),
        ).fetchone()
        is not None
    )


def build_steps(status: str) -> list[dict]:
    """把项目状态映射成 5 步进度条：done / active / pending / error。"""
    current = STATUS_TO_STEP.get(status, 0)
    error_at = ERROR_STEP.get(status)
    steps = []
    for index, label in enumerate(STEP_LABELS):
        if error_at is not None and index == error_at:
            state = "error"
        elif index < current:
            state = "done"
        elif index == current and error_at is None:
            state = "active"
        else:
            state = "pending"
        steps.append({"label": label, "state": state, "index": index + 1})
    return steps


# ------------------------------------------------------------------ 模板下载 --


@projects_bp.route("/projects/template/download")
@login_required
def download_template():
    path = os.path.join(current_app.root_path, "static", "templates", TEMPLATE_FILENAME)
    if not os.path.exists(path):
        flash("申报书模板暂不可用，请联系管理员", "error")
        abort(404)
    return send_file(
        path, as_attachment=True, download_name=TEMPLATE_FILENAME, mimetype=TEMPLATE_MIMETYPE
    )


# -------------------------------------------------------------- 管理员：批次 --


def _fetch_batches(active_only: bool = False) -> list[dict]:
    with _db() as conn:
        sql = """
            SELECT b.*, (SELECT COUNT(*) FROM projects p WHERE p.batch_id = b.id) AS project_count
            FROM batches b
        """
        if active_only:
            sql += " WHERE b.is_active = 1"
        sql += " ORDER BY b.start_date DESC, b.id DESC"
        return [dict(row) for row in conn.execute(sql).fetchall()]


@projects_bp.route("/admin/batches", methods=["GET", "POST"])
@role_required("admin")
def admin_batches():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        start_date = (request.form.get("start_date") or "").strip()
        end_date = (request.form.get("end_date") or "").strip()
        budget_raw = (request.form.get("max_budget") or "").strip()
        is_active = 1 if request.form.get("is_active") else 0

        errors = []
        if not name:
            errors.append("批次名称不能为空")
        for label, value in (("开始日期", start_date), ("结束日期", end_date)):
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                errors.append(f"{label}格式不正确")
        if start_date and end_date and not errors:
            if end_date < start_date:
                errors.append("结束日期不能早于开始日期")
        try:
            max_budget = float(budget_raw)
            if max_budget <= 0:
                errors.append("单项经费上限必须大于 0")
        except (TypeError, ValueError):
            errors.append("单项经费上限必须是数字")

        if errors:
            for message in errors:
                flash(message, "error")
            return redirect(url_for("projects.admin_batches"))

        with _db() as conn:
            conn.execute(
                """
                INSERT INTO batches (name, start_date, end_date, max_budget, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, start_date, end_date, round(max_budget, 2), is_active, _now()),
            )
        flash(f"已创建申报批次「{name}」", "success")
        return redirect(url_for("projects.admin_batches"))

    return render_template("admin/batches.html", batches=_fetch_batches())


@projects_bp.route("/admin/batches/<int:bid>/toggle", methods=["POST"])
@role_required("admin")
def toggle_batch(bid: int):
    with _db() as conn:
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (bid,)).fetchone()
        if batch is None:
            flash("批次不存在", "error")
            return redirect(url_for("projects.admin_batches"))
        new_state = 0 if batch["is_active"] else 1
        conn.execute("UPDATE batches SET is_active = ? WHERE id = ?", (new_state, bid))
    flash(f"批次「{batch['name']}」已{'启用' if new_state else '停用'}", "success")
    return redirect(url_for("projects.admin_batches"))


# ---------------------------------------------------------------- 申报表单 --

def _empty_form() -> dict:
    return {"batch_id": "", "title": "", "category": PROJECT_CATEGORIES[0], "summary": "", "budget_total": ""}


def _read_form() -> dict:
    return {
        "batch_id": (request.form.get("batch_id") or "").strip(),
        "title": (request.form.get("title") or "").strip(),
        "category": (request.form.get("category") or "").strip(),
        "summary": (request.form.get("summary") or "").strip(),
        "budget_total": (request.form.get("budget_total") or "").strip(),
    }


def _validate_project(
    form: dict, action: str, batches: list[dict]
) -> tuple[list[str], dict[str, str], float | None, dict | None]:
    errors: list[str] = []
    field_errors: dict[str, str] = {}

    def record(field: str, msg: str) -> None:
        errors.append(msg)
        field_errors.setdefault(field, msg)

    batch = next((b for b in batches if str(b["id"]) == form["batch_id"]), None)
    if batch is None:
        record("batch_id", "请选择有效的申报批次")
    elif action == "submit" and not batch["is_active"]:
        record("batch_id", "该批次已停止接收申报，请选择其他开放批次")

    if not form["title"]:
        record("title", "项目名称不能为空")
    elif len(form["title"]) > 120:
        record("title", "项目名称不超过 120 个字符")

    if form["category"] not in PROJECT_CATEGORIES:
        record("category", "请选择正确的项目类型")

    budget: float | None
    try:
        budget = round(float(form["budget_total"] or 0), 2)
    except (TypeError, ValueError):
        budget = None
        record("budget_total", "申请经费必须是数字")

    if action == "submit":
        if len(form["summary"]) < MIN_SUMMARY_LENGTH:
            record("summary", f"项目简介不少于 {MIN_SUMMARY_LENGTH} 字（当前 {len(form['summary'])} 字）")
        if budget is not None:
            if budget <= 0:
                record("budget_total", "申请经费必须大于 0")
            elif batch is not None and budget > float(batch["max_budget"]):
                record(
                    "budget_total",
                    f"申请经费不得超过该批次上限 ¥{float(batch['max_budget']):,.2f}",
                )
    elif budget is not None and budget < 0:
        record("budget_total", "申请经费不能为负数")

    return errors, field_errors, budget, batch


def _prepare_attachment(upload) -> tuple[str, bytes, str]:
    """只做校验与读取，不落盘。"""
    original = os.path.basename((upload.filename or "").strip())
    ext = os.path.splitext(original)[1].lower()
    if ext not in ALLOWED_ATTACHMENT_EXT:
        raise ValueError("附件格式不支持，仅允许 .pdf / .docx / .png / .jpg")
    data = upload.read()
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError("附件不得超过 10MB")
    if not data:
        raise ValueError("附件内容为空，请重新选择文件")
    return original, data, ext


def _upload_dir() -> str:
    """附件根目录：默认项目内 uploads/，可通过 UPLOAD_DIR 配置覆盖（便于测试隔离）。"""
    configured = current_app.config.get("UPLOAD_DIR")
    path = configured or os.path.join(current_app.root_path, "uploads")
    os.makedirs(path, exist_ok=True)
    return path


def _write_attachment(data: bytes, ext: str) -> str:
    stored = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(_upload_dir(), stored)
    handle = open(path, "xb")
    try:
        with handle:
            if handle.write(data) != len(data):
                raise OSError("附件写入不完整")
    except Exception:
        _discard_attachment(path)
        raise
    return f"uploads/{stored}"


def _discard_attachment(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        current_app.logger.exception("无法清理未提交的附件 %s", path)


class ProjectChanged(Exception):
    """编辑期间项目已提交或锁定。"""


@contextmanager
def _project_save(data, ext):
    """新文件独占创建。数据库提交失败时只清理本次写入的文件。"""
    relative = _write_attachment(data, ext) if data is not None else None
    try:
        with _db() as conn:
            yield conn, relative
    except Exception:
        if relative:
            _discard_attachment(os.path.join(_upload_dir(), os.path.basename(relative)))
        raise


def _render_form(project, form, batches, mode, status_code=200, field_errors=None):
    member_count = 1
    has_attachment = False
    if project is not None:
        with _db() as conn:
            member_count = conn.execute(
                """
                SELECT COUNT(*) FROM project_members
                WHERE project_id = ? AND invite_status IN ('accepted', 'pending')
                """,
                (project["id"],),
            ).fetchone()[0] or 1
        has_attachment = bool(project.get("attachment_path"))

    return (
        render_template(
            "projects/form.html",
            project=project,
            form=form,
            batches=batches,
            mode=mode,
            categories=PROJECT_CATEGORIES,
            member_count=member_count,
            has_attachment=has_attachment,
            field_errors=field_errors or {},
        ),
        status_code,
    )


@projects_bp.route("/projects/new", methods=["GET", "POST"])
@role_required("student")
def new_project():
    batches = _fetch_batches(active_only=True)

    if request.method == "POST":
        action = "submit" if request.form.get("action") == "submit" else "draft"
        form = _read_form()
        errors, field_errors, budget, batch = _validate_project(form, action, batches)

        attachment_original = attachment_data = attachment_ext = None
        upload = request.files.get("attachment")
        if upload is not None and (upload.filename or "").strip():
            try:
                attachment_original, attachment_data, attachment_ext = _prepare_attachment(upload)
            except ValueError as exc:
                errors.append(str(exc))
                field_errors.setdefault("attachment", str(exc))

        if errors:
            for message in errors:
                flash(message, "error")
            return _render_form(None, form, batches, "new", status_code=400, field_errors=field_errors)

        status = "pending_review" if action == "submit" else "draft"
        try:
            with _project_save(attachment_data, attachment_ext) as (conn, relative):
                user = _current_user(conn)
                cursor = conn.execute(
                    """
                    INSERT INTO projects
                        (batch_id, leader_id, title, category, summary, budget_total, status,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch["id"],
                        user["id"],
                        form["title"],
                        form["category"],
                        form["summary"],
                        budget,
                        status,
                        _now(),
                        _now(),
                    ),
                )
                pid = cursor.lastrowid
                conn.execute(
                    """
                    INSERT INTO project_members
                        (project_id, user_id, student_id, real_name, member_role, invite_status, created_at)
                    VALUES (?, ?, ?, ?, '负责人', 'accepted', ?)
                    """,
                    (pid, user["id"], user["student_id"], user["real_name"], _now()),
                )
                _audit(conn, pid, user["id"], "创建项目", f"新建项目《{form['title']}》，初始状态：{PROJECT_STATUS_LABELS[status]}")
                if action == "submit":
                    _audit(
                        conn,
                        pid,
                        user["id"],
                        "提交评审",
                        f"提交至「{batch['name']}」批次，申请经费 ¥{budget:,.2f}",
                    )

                if relative:
                    conn.execute(
                        "UPDATE projects SET attachment_name = ?, attachment_path = ? WHERE id = ?",
                        (attachment_original, relative, pid),
                    )

        except (OSError, sqlite3.Error):
            current_app.logger.exception("项目保存失败")
            message = "项目未保存，请重新选择附件后重试"
            flash(message, "error")
            return _render_form(None, form, batches, "new", 500, {"attachment": message})

        flash(
            "申报已提交，等待指导教师评审" if action == "submit" else "已保存为草稿，可稍后继续完善",
            "success",
        )
        return redirect(url_for("projects.project_detail", pid=pid))

    return _render_form(None, _empty_form(), batches, "new")


@projects_bp.route("/projects/<int:pid>/edit", methods=["GET", "POST"])
@role_required("student")
def edit_project(pid: int):
    with _db() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)

    if project["leader_id"] != user["id"]:
        return _forbidden("只有项目负责人可以编辑该项目")
    if project["status"] not in EDITABLE_STATUS:
        flash("该项目当前状态不允许修改", "warning")
        return redirect(url_for("projects.project_detail", pid=pid))

    batches = _fetch_batches(active_only=True)
    if all(str(b["id"]) != str(project["batch_id"]) for b in batches):
        batches.append(
            {
                "id": project["batch_id"],
                "name": project["batch_name"],
                "max_budget": project["batch_max_budget"],
                "is_active": project["batch_is_active"],
            }
        )

    form = {
        "batch_id": str(project["batch_id"]),
        "title": project["title"],
        "category": project["category"],
        "summary": project["summary"],
        "budget_total": f"{float(project['budget_total']):.2f}",
    }

    if request.method == "POST":
        action = "submit" if request.form.get("action") == "submit" else "draft"
        form = _read_form()
        errors, field_errors, budget, batch = _validate_project(form, action, batches)

        attachment_original = attachment_data = attachment_ext = None
        upload = request.files.get("attachment")
        if upload is not None and (upload.filename or "").strip():
            try:
                attachment_original, attachment_data, attachment_ext = _prepare_attachment(upload)
            except ValueError as exc:
                errors.append(str(exc))
                field_errors.setdefault("attachment", str(exc))

        if errors:
            for message in errors:
                flash(message, "error")
            return _render_form(project, form, batches, "edit", status_code=400, field_errors=field_errors)

        status = "pending_review" if action == "submit" else "draft"
        try:
            with _project_save(attachment_data, attachment_ext) as (conn, relative):
                changed = conn.execute(
                    """
                    UPDATE projects
                    SET batch_id = ?, title = ?, category = ?, summary = ?, budget_total = ?,
                        status = ?, updated_at = ?
                    WHERE id = ? AND leader_id = ? AND status IN ('draft', 'returned')
                    """,
                    (
                        batch["id"],
                        form["title"],
                        form["category"],
                        form["summary"],
                        budget,
                        status,
                        _now(),
                        pid,
                        user["id"],
                    ),
                )
                if not changed.rowcount:
                    raise ProjectChanged
                _audit(
                    conn,
                    pid,
                    user["id"],
                    "重新提交评审" if action == "submit" else "更新草稿",
                    f"《{form['title']}》当前状态：{PROJECT_STATUS_LABELS[status]}",
                )

                if relative:
                    conn.execute(
                        "UPDATE projects SET attachment_name = ?, attachment_path = ? WHERE id = ?",
                        (attachment_original, relative, pid),
                    )

        except ProjectChanged:
            return _bad_request("项目状态已改变，请刷新后重试")
        except (OSError, sqlite3.Error):
            current_app.logger.exception("项目保存失败")
            message = "项目未保存，请重新选择附件后重试"
            flash(message, "error")
            return _render_form(project, form, batches, "edit", 500, {"attachment": message})

        flash("已重新提交评审" if action == "submit" else "草稿已保存", "success")
        return redirect(url_for("projects.project_detail", pid=pid))

    return _render_form(project, form, batches, "edit")


@projects_bp.route("/projects/<int:pid>/withdraw", methods=["POST"])
@login_required
def withdraw_project(pid: int):
    """学生撤回申报：仅 pending_review 可用，撤回只改状态，数据一律保留。"""
    with _db() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)

        if project["leader_id"] != user["id"]:
            return _forbidden("只有项目负责人可以撤回申报")
        if project["status"] != "pending_review":
            return _bad_request(
                "只有「待评审」状态的项目可以撤回，当前状态为："
                + PROJECT_STATUS_LABELS.get(project["status"], project["status"])
            )

        conn.execute(
            "UPDATE projects SET status = 'draft', updated_at = ? WHERE id = ?",
            (_now(), pid),
        )
        _audit(
            conn,
            pid,
            user["id"],
            "撤回申报",
            "负责人将申报撤回为草稿；已填写的项目信息、申报书附件与团队成员全部保留",
        )

    flash("已撤回为草稿，可继续修改后重新提交", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


# ------------------------------------------------------------ 列表与详情 --


@projects_bp.route("/projects")
@login_required
def project_list():
    status = (request.args.get("status") or "").strip()
    category = (request.args.get("category") or "").strip()
    batch_id = (request.args.get("batch_id") or "").strip()
    keyword = (request.args.get("q") or "").strip()
    sort = (request.args.get("sort") or "updated_desc").strip()
    if sort not in PROJECT_SORT_SQL:
        sort = "updated_desc"
    try:
        page = max(1, int(request.args.get("page") or 1))
    except (TypeError, ValueError):
        page = 1

    sql = """
        SELECT p.*, u.real_name AS leader_name, b.name AS batch_name,
               (SELECT COUNT(*) FROM project_members m WHERE m.project_id = p.id
                AND m.invite_status IN ('accepted', 'pending')) AS member_count
        FROM projects p
        JOIN users u ON u.id = p.leader_id
        JOIN batches b ON b.id = p.batch_id
        WHERE 1 = 1
    """
    params: list = []

    if session.get("role") == "student":
        sql += f" AND {STUDENT_SCOPE}"
        params.extend([session["user_id"], session["user_id"]])

    if status == "established":
        sql += " AND p.status IN (?, ?, ?, ?)"
        params.extend(APPROVED_STATUSES)
    elif status in PROJECT_STATUS_LABELS:
        sql += " AND p.status = ?"
        params.append(status)
    if category in PROJECT_CATEGORIES:
        sql += " AND p.category = ?"
        params.append(category)
    if batch_id.isdigit():
        sql += " AND p.batch_id = ?"
        params.append(int(batch_id))
    if keyword:
        sql += " AND (p.title LIKE ? OR u.real_name LIKE ?)"
        params.extend([f"%{keyword}%", f"%{keyword}%"])

    sql += f" ORDER BY {PROJECT_SORT_SQL[sort]}"

    with _db() as conn:
        all_projects = [dict(row) for row in conn.execute(sql, params).fetchall()]
        batches = [
            dict(row)
            for row in conn.execute(
                "SELECT id, name FROM batches ORDER BY start_date DESC, id DESC"
            ).fetchall()
        ]

    total = len(all_projects)
    pages = max(1, (total + PROJECT_LIST_PAGE_SIZE - 1) // PROJECT_LIST_PAGE_SIZE)
    if page > pages:
        page = pages
    offset = (page - 1) * PROJECT_LIST_PAGE_SIZE
    projects = all_projects[offset:offset + PROJECT_LIST_PAGE_SIZE]

    summary = {
        "total": total,
        "pending": sum(1 for p in all_projects if p["status"] == "pending_review"),
        "approved": sum(
            1 for p in all_projects if p["status"] in APPROVED_STATUSES
        ),
        "draft": sum(1 for p in all_projects if p["status"] in ("draft", "returned")),
    }
    pagination = {
        "page": page,
        "per_page": PROJECT_LIST_PAGE_SIZE,
        "total": total,
        "pages": pages,
        "has_prev": page > 1,
        "has_next": page < pages,
        "start_idx": offset + 1 if total else 0,
        "end_idx": min(offset + len(projects), total),
    }

    return render_template(
        "projects/list.html",
        projects=projects,
        batches=batches,
        summary=summary,
        pagination=pagination,
        status_labels={**PROJECT_STATUS_LABELS, "established": "已立项（含实施与结题）"},
        status=status,
        category=category,
        batch_id=batch_id,
        keyword=keyword,
        sort=sort,
        sort_options=PROJECT_SORT_OPTIONS,
        categories=PROJECT_CATEGORIES,
        member_limit=MEMBER_LIMIT,
    )


def evaluate_budget_health(
    total: float, used: float, progress_count: int, status: str
) -> dict:
    """基于预算执行率与阶段进度记录评估经费-进度偏差健康度（EVPM 预警思想）。"""
    total = round(float(total or 0), 2)
    used = round(float(used or 0), 2)
    remaining = round(total - used, 2)
    ratio = round(used / total * 100, 1) if total > 0 else 0.0

    if status not in APPROVED_STATUSES:
        return {
            "level": "idle",
            "label": "立项后启用监控",
            "tone": "neutral",
            "detail": "立项通过后实时跟踪预算执行率与阶段进度偏差",
            "is_alert": False,
        }
    if status == "completed":
        return {
            "level": "archived",
            "label": "结题归档正常",
            "tone": "ok",
            "detail": f"最终预算执行率 {ratio:.1f}%（累计 {progress_count} 条进度记录），账目已只读锁定",
            "is_alert": False,
        }
    if ratio >= 95.0:
        return {
            "level": "critical",
            "label": "临近超支预警",
            "tone": "danger",
            "detail": f"预算已消耗 {ratio:.1f}%（剩余 ¥{remaining:,.2f}），逼近红线请严控支出",
            "is_alert": True,
        }
    if ratio >= 60.0 and progress_count < 2:
        return {
            "level": "burn_mismatch",
            "label": "高消耗低进度预警",
            "tone": "warn",
            "detail": f"经费已消耗 {ratio:.1f}%，但仅登记 {progress_count} 条阶段进度，建议及时补充研发进展",
            "is_alert": True,
        }
    if ratio >= 80.0:
        return {
            "level": "high_usage",
            "label": "高执行率提醒",
            "tone": "warn",
            "detail": f"预算已执行 {ratio:.1f}%，建议统筹后续支出并预留结题余量",
            "is_alert": True,
        }
    return {
        "level": "healthy",
        "label": "经费与进度匹配正常",
        "tone": "ok",
        "detail": f"预算执行率 {ratio:.1f}%，已登记 {progress_count} 条阶段进度，节奏平稳",
        "is_alert": False,
    }


@projects_bp.route("/projects/<int:pid>")
@login_required
def project_detail(pid: int):
    with _db() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)

        if not can_view_project(conn, project, user):
            return _forbidden("您不是该项目成员，无权查看该项目")

        members = [
            dict(row)
            for row in conn.execute(
                """
                SELECT * FROM project_members WHERE project_id = ?
                ORDER BY CASE member_role WHEN '负责人' THEN 0 ELSE 1 END, id
                """,
                (pid,),
            ).fetchall()
        ]
        logs = [
            dict(row)
            for row in conn.execute(
                """
                SELECT a.*, u.real_name AS operator_name
                FROM audit_logs a JOIN users u ON u.id = a.operator_id
                WHERE a.project_id = ? ORDER BY a.id DESC
                """,
                (pid,),
            ).fetchall()
        ]
        reviews = [
            dict(row)
            for row in conn.execute(
                """
                SELECT r.*, u.real_name AS reviewer_name
                FROM reviews r JOIN users u ON u.id = r.reviewer_id
                WHERE r.project_id = ? ORDER BY r.id DESC
                """,
                (pid,),
            ).fetchall()
        ]
        progress_list = [
            dict(row)
            for row in conn.execute(
                """
                SELECT g.*, u.real_name AS author_name
                FROM progress_logs g JOIN users u ON u.id = g.author_id
                WHERE g.project_id = ? ORDER BY g.id DESC
                """,
                (pid,),
            ).fetchall()
        ]
        expenses = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM expenses WHERE project_id = ? ORDER BY id DESC", (pid,)
            ).fetchall()
        ]
        used_budget = float(
            conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?", (pid,)
            ).fetchone()[0]
        )

    total_budget = float(project["budget_total"])
    used = round(used_budget, 2)
    remaining = round(total_budget - used, 2)
    usage_ratio = round(used / total_budget * 100, 1) if total_budget > 0 else 0.0

    status = project["status"]
    budget_health = evaluate_budget_health(total_budget, used, len(progress_list), status)
    is_leader = user["id"] == project["leader_id"]
    is_member = is_leader or any(
        m["user_id"] == user["id"] and m["invite_status"] == "accepted" for m in members
    )

    can_edit = is_leader and status in EDITABLE_STATUS
    invitations_open = status not in INVITATION_LOCKED
    can_invite = is_leader and user["role"] == "student" and invitations_open
    member_total = sum(m["invite_status"] in ("pending", "accepted") for m in members)
    pending_count = sum(1 for m in members if m["invite_status"] == "pending")

    latest_reviewer_id = reviews[0]["reviewer_id"] if reviews else None
    permissions = {
        "review": user["role"] == "teacher" and status == "pending_review",
        "approve": user["role"] == "admin" and status == "pending_approval",
        "progress": is_member and status == "approved",
        "expense": is_member and status == "approved",
        "final_submit": is_leader and status == "approved",
        "final_review": user["role"] == "admin" and status == "final_submitted",
        "withdraw": is_leader and status == "pending_review",
        "review_withdraw": (
            user["role"] == "teacher"
            and status in ("pending_approval", "returned")
            and (latest_reviewer_id is None or latest_reviewer_id == user["id"])
        ),
        "approve_withdraw": user["role"] == "admin" and status in ("approved", "rejected"),
    }

    return render_template(
        "projects/detail.html",
        project=project,
        members=members,
        logs=logs,
        reviews=reviews,
        progress_list=progress_list,
        expenses=expenses,
        budget={
            "total": total_budget,
            "used": used,
            "remaining": remaining,
            "ratio": usage_ratio,
            "health": budget_health,
        },
        steps=build_steps(project["status"]),
        can_edit=can_edit,
        can_invite=can_invite,
        pending_count=pending_count,
        member_total=member_total,
        invitations_open=invitations_open,
        member_limit=MEMBER_LIMIT,
        permissions=permissions,
        is_locked=status == "completed",
        is_member=is_member,
        is_leader=is_leader,
    )


@projects_bp.route("/projects/<int:pid>/attachment")
@login_required
def download_attachment(pid: int):
    with _db() as conn:
        project = _load_project(conn, pid)
        user = _current_user(conn)
        allowed = can_view_project(conn, project, user)
        if not allowed:
            return _forbidden("您无权下载该项目附件")
        name = project["attachment_name"]
        relative = project["attachment_path"]

    if not relative:
        flash("该项目尚未上传附件", "warning")
        return redirect(url_for("projects.project_detail", pid=pid))

    path = os.path.join(_upload_dir(), os.path.basename(relative.replace("\\", "/")))
    if not os.path.exists(path):
        flash("附件文件已丢失，请联系项目负责人重新上传", "error")
        return redirect(url_for("projects.project_detail", pid=pid))

    return send_file(path, as_attachment=True, download_name=name or os.path.basename(path))


# ---------------------------------------------------------------- 组队邀请 --


@projects_bp.route("/projects/<int:pid>/invite", methods=["POST"])
@role_required("student")
def invite_member(pid: int):
    student_id = (request.form.get("student_id") or "").strip()

    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        project = _load_project(conn, pid)
        user = _current_user(conn)

        if project["leader_id"] != user["id"]:
            return _forbidden("只有项目负责人可以邀请队友")
        if project["status"] in INVITATION_LOCKED:
            return _bad_request("当前项目状态已锁定或已终止，不能继续邀请成员")

        if not (len(student_id) == 12 and student_id.isdigit()):
            flash("请输入 12 位纯数字学号", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        if student_id == (user["student_id"] or ""):
            flash("不能邀请自己加入团队", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        target = conn.execute(
            "SELECT id, real_name, student_id, role FROM users WHERE student_id = ? AND role = 'student'",
            (student_id,),
        ).fetchone()
        if target is None:
            flash("该学号尚未注册学生账号，请提醒对方先完成注册", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        duplicated = conn.execute(
            "SELECT 1 FROM project_members WHERE project_id = ? AND (user_id = ? OR student_id = ?)",
            (pid, target["id"], student_id),
        ).fetchone()
        if duplicated:
            flash("该同学已在团队中或已被邀请", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        total = conn.execute(
            "SELECT COUNT(*) FROM project_members WHERE project_id = ? AND invite_status IN ('accepted', 'pending')",
            (pid,),
        ).fetchone()[0]
        if total >= MEMBER_LIMIT:
            flash(f"团队成员（含待处理邀请）已达 {MEMBER_LIMIT} 人上限", "error")
            return redirect(url_for("projects.project_detail", pid=pid))

        invitation = conn.execute(
            """
            INSERT INTO project_members
                (project_id, user_id, student_id, real_name, member_role, invite_status, created_at)
            VALUES (?, ?, ?, ?, '成员', 'pending', ?)
            """,
            (pid, target["id"], target["student_id"], target["real_name"], _now()),
        )
        _audit(conn, pid, user["id"], "邀请队友", f"向 {target['real_name']}（{student_id}）发送组队邀请")
        _notify(
            conn,
            target["id"],
            "收到组队邀请",
            f"{user['real_name']} 邀请你加入项目《{project['title']}》。（邀请编号 {invitation.lastrowid}）",
        )

    flash(f"已向 {target['real_name']} 发送组队邀请", "success")
    return redirect(url_for("projects.project_detail", pid=pid))


@projects_bp.route("/invitations/<int:mid>/respond", methods=["POST"])
@role_required("student")
def respond_invitation(mid: int):
    decision = request.form.get("action")

    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        member = conn.execute(
            """
            SELECT m.*, p.title AS project_title, p.status, p.leader_id, u.real_name AS leader_name
            FROM project_members m
            JOIN projects p ON p.id = m.project_id
            JOIN users u ON u.id = p.leader_id
            WHERE m.id = ?
            """,
            (mid,),
        ).fetchone()

        if member is None:
            abort(404)
        if member["user_id"] != session.get("user_id"):
            return _forbidden("该邀请不属于当前账号")

        if member["status"] in INVITATION_LOCKED:
            return _bad_request("项目已归档或终止，不能处理该邀请")

        if member["invite_status"] != "pending":
            flash("该邀请已处理过，无需重复操作", "warning")
            return redirect(url_for("projects.notifications"))

        if decision not in ("accept", "reject"):
            flash("无效的操作", "error")
            return redirect(url_for("projects.notifications"))

        status = "accepted" if decision == "accept" else "declined"
        conn.execute("UPDATE project_members SET invite_status = ? WHERE id = ?", (status, mid))

        # 新通知按邀请编号定位。旧消息与对应邀请均唯一时才回填，重名时保留原消息。
        legacy = f"{member['leader_name']} 邀请你加入项目《{member['project_title']}》，请前往通知中心处理。"
        result = "已同意" if decision == "accept" else "已拒绝"
        conn.execute(
            """
            UPDATE notifications SET is_read = 1, content = :result
            WHERE id = COALESCE(
                (SELECT id FROM notifications WHERE user_id = :uid AND title = '收到组队邀请'
                 AND content LIKE :suffix LIMIT 1),
                (SELECT MIN(id) FROM notifications WHERE user_id = :uid AND title = '收到组队邀请'
                 AND content = :legacy HAVING COUNT(*) = 1 AND (
                     SELECT COUNT(*) FROM project_members m
                     JOIN projects p ON p.id = m.project_id
                     JOIN users u ON u.id = p.leader_id
                     WHERE m.user_id = :uid AND m.member_role = '成员'
                       AND p.title = :title AND u.real_name = :leader
                 ) = 1)
            )
            """,
            {"result": f"你{result}《{member['project_title']}》的组队邀请。（邀请编号 {mid}）",
             "uid": session["user_id"], "suffix": f"%（邀请编号 {mid}）", "legacy": legacy,
             "title": member["project_title"], "leader": member["leader_name"]},
        )

        _audit(
            conn,
            member["project_id"],
            session["user_id"],
            "同意加入团队" if decision == "accept" else "拒绝组队邀请",
            f"{session.get('real_name')} {'接受' if decision == 'accept' else '拒绝了'}《{member['project_title']}》的组队邀请",
        )
        _notify(
            conn,
            member["leader_id"],
            "队友邀请有了结果",
            f"{session.get('real_name')} {'已同意加入' if decision == 'accept' else '拒绝加入'}项目《{member['project_title']}》。",
        )
        project_id = member["project_id"]

    flash("已加入团队" if decision == "accept" else "已拒绝该邀请", "success")
    if decision == "reject":
        return redirect(url_for("projects.notifications"))
    return redirect(url_for("projects.project_detail", pid=project_id))


# ---------------------------------------------------------------- 通知中心 --


@projects_bp.route("/notifications")
@login_required
def notifications():
    user_id = session["user_id"]

    with _db() as conn:
        messages = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC, id DESC",
                (user_id,),
            ).fetchall()
        ]
        invitations = [
            dict(row)
            for row in conn.execute(
                """
                SELECT m.*, p.title AS project_title, p.category, b.name AS batch_name,
                       u.real_name AS leader_name, u.college AS leader_college
                FROM project_members m
                JOIN projects p ON p.id = m.project_id
                JOIN batches b ON b.id = p.batch_id
                JOIN users u ON u.id = p.leader_id
                WHERE m.invite_status = 'pending'
                  AND m.user_id = ? AND p.status NOT IN (?, ?)
                ORDER BY m.id DESC
                """,
                (user_id, *INVITATION_LOCKED),
            ).fetchall()
        ]

    unread = sum(1 for m in messages if not m["is_read"])
    return render_template(
        "notifications.html", messages=messages, invitations=invitations, unread=unread
    )


@projects_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all_notifications():
    with _db() as conn:
        cursor = conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
            (session["user_id"],),
        )
        changed = cursor.rowcount
    flash(f"已将 {changed} 条通知标记为已读" if changed else "没有未读通知", "success")
    return redirect(url_for("projects.notifications"))