"""Flask 应用工厂：装配蓝图、上下文、首页与错误页。

启动：
    python app.py
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime

from flask import Flask, redirect, render_template, session, url_for

from ai_assistant import ai_bp
from auth import ROLE_LABELS, auth_bp, login_required
from db import get_connection, init_db
from projects import PROJECT_STATUS_LABELS, projects_bp
from workflow import workflow_bp

DEFAULT_SECRET_KEY = "dachuang-dev-secret-key-2026"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("DACHUANG_SECRET_KEY", DEFAULT_SECRET_KEY)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    app.config["DB_PATH"] = init_db(db_path)
    app.config["UPLOAD_DIR"] = os.path.join(app.root_path, "uploads")

    app.register_blueprint(auth_bp)
    app.register_blueprint(projects_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(workflow_bp)

    # ------------------------------------------------------------ 数据小工具 --

    def _connect() -> sqlite3.Connection:
        return get_connection(app.config["DB_PATH"])

    def _current_user():
        user_id = session.get("user_id")
        if not user_id:
            return None
        conn = _connect()
        try:
            row = conn.execute(
                """
                SELECT id, username, role, student_id, real_name, college,
                       must_change_password, created_at
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
            return dict(row) if row else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def _contact_settings() -> dict[str, str]:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT key, value FROM system_settings WHERE key LIKE 'human_contact_%'"
            ).fetchall()
            return {row["key"]: row["value"] for row in rows}
        except sqlite3.Error:
            return {}
        finally:
            conn.close()

    # ------------------------------------------------------------ 上下文注入 --

    @app.context_processor
    def inject_globals():
        user = _current_user()
        unread = 0
        if user:
            conn = _connect()
            try:
                unread = conn.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                    (user["id"],),
                ).fetchone()[0]
            except sqlite3.Error:
                unread = 0
            finally:
                conn.close()

        contact = _contact_settings()
        return {
            "current_user": user,
            "unread_count": unread,
            "contact": contact,
            "role_labels": ROLE_LABELS,
            "status_labels": PROJECT_STATUS_LABELS,
            "current_year": datetime.now().year,
        }

    @app.template_filter("money")
    def _money(value) -> str:
        try:
            return f"¥{float(value):,.2f}"
        except (TypeError, ValueError):
            return "¥0.00"

    # ---------------------------------------------------------------- 首页 --

    @app.route("/")
    @login_required
    def index():
        user = _current_user()
        if user is None:
            session.clear()
            return redirect(url_for("auth.login"))

        stats, recent_projects, active_batches = _dashboard_data(app.config["DB_PATH"], user)
        quick_links = _quick_links(user["role"])

        return render_template(
            "dashboard.html",
            stats=stats,
            recent_projects=recent_projects,
            active_batches=active_batches,
            quick_links=quick_links,
            today=datetime.now().strftime("%Y年%m月%d日"),
        )

    # ------------------------------------------------------------ 错误页面 --

    @app.errorhandler(403)
    def handle_403(error):
        return (
            render_template(
                "error.html",
                code=403,
                title="权限不足",
                message="当前账号无权访问该页面，如需操作请联系管理员。",
            ),
            403,
        )

    @app.errorhandler(404)
    def handle_404(error):
        return (
            render_template(
                "error.html",
                code=404,
                title="页面不存在",
                message="您访问的地址不存在，或对应内容已被移除。",
            ),
            404,
        )

    @app.errorhandler(413)
    def handle_413(error):
        return (
            render_template(
                "error.html",
                code=413,
                title="文件过大",
                message="上传文件超过 10MB 限制，请压缩后重试。",
            ),
            413,
        )

    return app


# --------------------------------------------------------------- 首页数据 --


def _dashboard_data(db_path: str, user: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """按角色装配统计卡片、最近项目与开放批次。"""
    conn = get_connection(db_path)
    try:
        active_batches = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, name, start_date, end_date, max_budget
                FROM batches
                WHERE is_active = 1
                ORDER BY start_date DESC, id DESC
                LIMIT 4
                """
            ).fetchall()
        ]
        if user["role"] == "student":
            mine = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE leader_id = ?", (user["id"],)
            ).fetchone()[0]
            joined = conn.execute(
                """
                SELECT COUNT(DISTINCT p.id) FROM projects p
                JOIN project_members m ON m.project_id = p.id
                WHERE m.user_id = ? OR m.student_id = ?
                """,
                (user["id"], user["student_id"]),
            ).fetchone()[0]
            pending = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE leader_id = ? AND status = 'pending_review'",
                (user["id"],),
            ).fetchone()[0]
            approved = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE leader_id = ? AND status IN ('approved', 'in_progress', 'final_submitted', 'completed')",
                (user["id"],),
            ).fetchone()[0]

            stats = [
                {"label": "我负责的项目", "value": mine, "hint": "本人担任负责人", "tone": "purple",
                 "href": "/projects"},
                {"label": "参与的项目", "value": joined, "hint": "含团队成员身份", "tone": "blue",
                 "href": "/projects"},
                {"label": "待评审", "value": pending, "hint": "等待导师审核意见", "tone": "amber",
                 "href": "/projects?status=pending_review"},
                {"label": "已立项", "value": approved, "hint": "进入实施或已结题", "tone": "green",
                 "href": "/projects?status=approved"},
            ]
            recent = conn.execute(
                """
                SELECT p.id, p.title, p.category, p.summary, p.status, p.budget_total, p.updated_at, u.real_name AS leader_name
                FROM projects p JOIN users u ON u.id = p.leader_id
                WHERE p.leader_id = ?
                   OR p.id IN (SELECT project_id FROM project_members WHERE user_id = ? OR student_id = ?)
                ORDER BY p.updated_at DESC LIMIT 6
                """,
                (user["id"], user["id"], user["student_id"]),
            ).fetchall()

        elif user["role"] == "teacher":
            pending = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status = 'pending_review'"
            ).fetchone()[0]
            reviewed = conn.execute(
                "SELECT COUNT(*) FROM reviews WHERE reviewer_id = ?", (user["id"],)
            ).fetchone()[0]
            average = conn.execute(
                "SELECT COALESCE(ROUND(AVG(score), 1), 0) FROM reviews WHERE reviewer_id = ?",
                (user["id"],),
            ).fetchone()[0]
            students = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'student'"
            ).fetchone()[0]

            stats = [
                {"label": "待评审项目", "value": pending, "hint": "等待给出评审结论", "tone": "amber",
                 "href": "/reviews"},
                {"label": "我已评审", "value": reviewed, "hint": "累计提交评审记录", "tone": "purple",
                 "href": "/reviews"},
                {"label": "平均评分", "value": average, "hint": "本人评审均分", "tone": "blue",
                 "href": "/reviews"},
                {"label": "已注册学生", "value": students, "hint": "平台活跃学生账号", "tone": "green"},
            ]
            recent = conn.execute(
                """
                SELECT p.id, p.title, p.category, p.summary, p.status, p.budget_total, p.updated_at, u.real_name AS leader_name
                FROM projects p JOIN users u ON u.id = p.leader_id
                WHERE p.status = 'pending_review'
                ORDER BY p.created_at DESC LIMIT 6
                """
            ).fetchall()

        else:  # admin
            pending_approval = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status = 'pending_approval'"
            ).fetchone()[0]
            final_submitted = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status = 'final_submitted'"
            ).fetchone()[0]
            projects_total = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            roster_total = conn.execute("SELECT COUNT(*) FROM student_roster").fetchone()[0]

            stats = [
                {"label": "待立项审批", "value": pending_approval, "hint": "导师已推荐，待终审", "tone": "purple",
                 "href": "/projects?status=pending_approval"},
                {"label": "结题待验收", "value": final_submitted, "hint": "已提交结题材料", "tone": "amber",
                 "href": "/projects?status=final_submitted"},
                {"label": "项目总数", "value": projects_total, "hint": "全部批次累计申报", "tone": "blue",
                 "href": "/admin/analytics"},
                {"label": "在册学生", "value": roster_total, "hint": "可用于注册实名核验", "tone": "green",
                 "href": "/admin/roster"},
            ]
            recent = conn.execute(
                """
                SELECT p.id, p.title, p.category, p.summary, p.status, p.budget_total, p.updated_at, u.real_name AS leader_name
                FROM projects p JOIN users u ON u.id = p.leader_id
                ORDER BY CASE p.status
                    WHEN 'pending_approval' THEN 0
                    WHEN 'final_submitted' THEN 1
                    ELSE 2 END,
                    p.updated_at DESC
                LIMIT 6
                """
            ).fetchall()

        return stats, [dict(row) for row in recent], active_batches
    finally:
        conn.close()


def _quick_links(role: str) -> list[dict]:
    """快捷入口：已实现的直接可点，未实现的标注开放阶段。"""
    ai_help = {"title": "AI 政策答疑", "desc": "4 类大创政策问答，答不上自动转人工", "href": "/ai/qa", "tone": "blue"}
    common = [
        {
            "title": "修改密码",
            "desc": "更换登录密码，保障账号安全",
            "href": "/change-password",
            "tone": "blue",
        }
    ]
    if role == "admin":
        return [
            {"title": "数据看板", "desc": "立项率、经费执行率与学院汇总", "href": "/admin/analytics", "tone": "teal"},
            {"title": "批次管理", "desc": "开放申报批次、设置单项经费上限", "href": "/admin/batches", "tone": "amber"},
            {"title": "全部项目", "desc": "查看全校申报与立项进展", "href": "/projects", "tone": "teal"},
            {"title": "用户管理", "desc": "查看账号、重置密码", "href": "/admin/users", "tone": "teal"},
            {"title": "名册管理", "desc": "维护学籍名册、CSV 批量导入", "href": "/admin/roster", "tone": "green"},
            {"title": "AI 与联系方式配置", "desc": "三级降级模式、密钥与人工窗口", "href": "/admin/settings", "tone": "blue"},
        ] + common
    if role == "teacher":
        return [
            {"title": "评审中心", "desc": "待评审项目与历史评审记录", "href": "/reviews", "tone": "amber"},
            {"title": "全部项目", "desc": "浏览所有项目与团队成员", "href": "/projects", "tone": "teal"},
            ai_help,
        ] + common
    return [
        {"title": "项目申报", "desc": "提交立项申请、预算与申报书", "href": "/projects/new", "tone": "teal"},
        {"title": "我的项目", "desc": "查看进度、团队与附件", "href": "/projects", "tone": "green"},
        {"title": "通知中心", "desc": "组队邀请与站内消息", "href": "/notifications", "tone": "amber"},
        ai_help,
        {"title": "申报书模板", "desc": "下载标准立项申报书 Word 模板", "href": "/projects/template/download", "tone": "teal"},
    ] + common


if os.environ.get("VERCEL"):
    _vercel_db = "/tmp/dachuang.db"
    _vercel_uploads = "/tmp/uploads"
    _seed_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "dachuang.db")
    if os.path.exists(_seed_db) and not os.path.exists(_vercel_db):
        import shutil
        shutil.copyfile(_seed_db, _vercel_db)
    os.makedirs(_vercel_uploads, exist_ok=True)
    app = create_app(_vercel_db)
    app.config["UPLOAD_DIR"] = _vercel_uploads


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=True)