"""认证与权限模块。

包含三块内容：
    1. 通用装饰器：@login_required / @role_required(*roles)
    2. 账号生命周期：登录、退出、注册（名册核验）、修改密码
    3. 管理员后台：用户列表与重置密码、在校生名册维护与 CSV 批量导入

约定：
    * 浏览器请求 → 重定向 / 渲染错误页
    * API 请求（/api/ 前缀、JSON 请求体、Accept: application/json）→ 返回 JSON + 401/403
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from functools import wraps

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_connection

auth_bp = Blueprint("auth", __name__)

STUDENT_ID_PATTERN = re.compile(r"^\d{12}$")
ROLE_LABELS = {"student": "学生", "teacher": "指导教师", "admin": "管理员"}
MIN_PASSWORD_LENGTH = 6
DEFAULT_RESET_PASSWORD = "123456"
ROSTER_MISMATCH_MESSAGE = "学号与姓名核验未通过，请确认或联系管理员更新名册"

CSV_COLUMNS = ("student_id", "real_name", "college")
CSV_HEADER_ALIASES = {
    "student_id": {"student_id", "学号"},
    "real_name": {"real_name", "姓名", "名字"},
    "college": {"college", "学院", "院系"},
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def _db():
    """每次请求内短连接，用完即关，避免长连接被 SQLite 锁住。"""
    conn = get_connection(current_app.config["DB_PATH"])
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _wants_json() -> bool:
    """判断调用方是否期望 JSON 而不是 HTML 页面。"""
    if request.path.startswith("/api/"):
        return True
    if request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.accept_mimetypes
    return bool(accept.accept_json and not accept.accept_html)


def _unauthorized():
    if _wants_json():
        return jsonify({"ok": False, "error": "未登录或登录已过期"}), 401
    flash("请先登录后再访问该页面", "warning")
    return redirect(url_for("auth.login", next=request.path))


def _forbidden(message: str = "您没有访问该页面的权限"):
    if _wants_json():
        return jsonify({"ok": False, "error": message}), 403
    return render_template("error.html", code=403, title="权限不足", message=message), 403


def login_required(view):
    """未登录：HTML 跳登录页，API 返回 401。"""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return _unauthorized()
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles: str):
    """先要求登录，再校验角色；角色不符统一返回 403。"""

    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                return _forbidden(
                    f"该页面仅限{('/'.join(ROLE_LABELS.get(r, r) for r in roles))}访问"
                )
            return view(*args, **kwargs)

        return wrapped

    return decorator


def _password_of_reset(student_id: str | None) -> str:
    """重置密码规则：学号后 6 位；没有学号或长度不足则用默认密码。"""
    tail = (student_id or "")[-6:]
    return tail if len(tail) == 6 and tail.isdigit() else DEFAULT_RESET_PASSWORD


def _notify(conn: sqlite3.Connection, user_id: int, title: str, content: str) -> None:
    conn.execute(
        """
        INSERT INTO notifications (user_id, title, content, is_read, created_at)
        VALUES (?, ?, ?, 0, ?)
        """,
        (user_id, title, content, _now()),
    )


# --------------------------------------------------------------- 登录 / 退出 --


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        field_errors: dict[str, str] = {}

        if not username:
            field_errors["username"] = "请输入用户名"
        if not password:
            field_errors["password"] = "请输入登录密码"

        if field_errors:
            flash("请输入用户名和密码", "error")
            return render_template("login.html", username=username, field_errors=field_errors), 400

        with _db() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()

        if row is None or not check_password_hash(row["password_hash"], password):
            flash("用户名或密码不正确", "error")
            field_errors["password"] = "用户名或密码不正确，请检查后重试"
            return render_template("login.html", username=username, field_errors=field_errors), 401

        session.clear()
        session["user_id"] = row["id"]
        session["username"] = row["username"]
        session["role"] = row["role"]
        session["real_name"] = row["real_name"]
        session["student_id"] = row["student_id"]
        session["must_change_password"] = int(row["must_change_password"] or 0)
        session["login_seq"] = uuid.uuid4().hex[:10]

        flash(f"欢迎回来，{row['real_name']}", "success")

        next_url = request.args.get("next") or request.form.get("next") or ""
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("index"))

    return render_template("login.html", username="", field_errors={})


@auth_bp.route("/logout")
def logout():
    session.clear()
    flash("您已安全退出登录", "success")
    return redirect(url_for("auth.login"))


# -------------------------------------------------------------------- 注册 --


def bind_verified_members(conn: sqlite3.Connection, uid: int | None = None) -> None:
    """注册或启动时仅关联名册、学生账号和预置成员一致的空位，保留邀请状态。"""
    conn.execute(
        """
        UPDATE project_members AS m
        SET user_id = u.id
        FROM users AS u JOIN student_roster AS r ON r.student_id = u.student_id
        WHERE m.user_id IS NULL AND m.member_role = '成员'
          AND m.invite_status IN ('pending', 'accepted')
          AND u.role = 'student' AND (? IS NULL OR u.id = ?)
          AND m.student_id = u.student_id AND length(u.student_id) = 12
          AND u.student_id NOT GLOB '*[^0-9]*'
          AND m.real_name = u.real_name AND r.real_name = u.real_name
          AND EXISTS (SELECT 1 FROM projects p WHERE p.id = m.project_id
                      AND p.leader_id <> u.id AND p.status NOT IN ('completed', 'rejected'))
          AND NOT EXISTS (SELECT 1 FROM project_members other
                          WHERE other.project_id = m.project_id AND other.id <> m.id
                            AND (other.user_id = u.id OR other.student_id = m.student_id))
        """,
        (uid, uid),
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("index"))

    form = {"student_id": "", "real_name": "", "username": ""}

    if request.method == "POST":
        student_id = (request.form.get("student_id") or "").strip()
        real_name = (request.form.get("real_name") or "").strip()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        form.update(student_id=student_id, real_name=real_name, username=username)

        error = None
        field_errors: dict[str, str] = {}
        if not STUDENT_ID_PATTERN.match(student_id):
            error = "学号格式不正确，应为 12 位纯数字"
            field_errors["student_id"] = error
        elif not real_name:
            error = "请填写真实姓名"
            field_errors["real_name"] = error
        elif not username:
            error = "请填写用户名"
            field_errors["username"] = error
        elif len(username) < 3:
            error = "用户名至少 3 个字符"
            field_errors["username"] = error
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"密码至少 {MIN_PASSWORD_LENGTH} 位"
            field_errors["password"] = error
        elif password != confirm_password:
            error = "两次输入的密码不一致"
            field_errors["confirm_password"] = error

        if error is None:
            with _db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                roster = conn.execute(
                    "SELECT real_name, college FROM student_roster WHERE student_id = ?",
                    (student_id,),
                ).fetchone()

                if roster is None or roster["real_name"].strip() != real_name:
                    error = ROSTER_MISMATCH_MESSAGE
                    field_errors["student_id"] = error
                    field_errors["real_name"] = "请核对与在册名册一致的姓名"
                elif conn.execute(
                    "SELECT 1 FROM users WHERE student_id = ?", (student_id,)
                ).fetchone():
                    error = "该学号已注册，请直接登录或联系管理员重置密码"
                    field_errors["student_id"] = error
                elif conn.execute(
                    "SELECT 1 FROM users WHERE username = ?", (username,)
                ).fetchone():
                    error = "用户名已被占用，请更换"
                    field_errors["username"] = error
                else:
                    cursor = conn.execute(
                        """
                        INSERT INTO users
                            (username, password_hash, role, student_id, real_name,
                             college, must_change_password, created_at)
                        VALUES (?, ?, 'student', ?, ?, ?, 0, ?)
                        """,
                        (
                            username,
                            generate_password_hash(password),
                            student_id,
                            roster["real_name"],
                            roster["college"],
                            _now(),
                        ),
                    )
                    bind_verified_members(conn, cursor.lastrowid)
                    _notify(
                        conn,
                        cursor.lastrowid,
                        "注册成功",
                        "欢迎加入大学生创新创业项目管理系统，请完善个人信息并关注项目申报通知。",
                    )

            if error is None:
                flash(f"注册成功，请使用用户名「{username}」登录", "success")
                return redirect(url_for("auth.login"))

        flash(error, "error")
        return render_template("register.html", form=form, field_errors=field_errors), 400

    return render_template("register.html", form=form, field_errors={})


# ---------------------------------------------------------------- 修改密码 --


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        old_password = request.form.get("old_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        error = None
        field_errors: dict[str, str] = {}
        if not old_password:
            error = "请输入原密码"
            field_errors["old_password"] = error
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"新密码至少 {MIN_PASSWORD_LENGTH} 位"
            field_errors["new_password"] = error
        elif new_password != confirm_password:
            error = "两次输入的新密码不一致"
            field_errors["confirm_password"] = error
        elif new_password == old_password:
            error = "新密码不能与原密码相同"
            field_errors["new_password"] = error

        if error is None:
            with _db() as conn:
                row = conn.execute(
                    "SELECT password_hash FROM users WHERE id = ?",
                    (session["user_id"],),
                ).fetchone()

                if row is None or not check_password_hash(row["password_hash"], old_password):
                    error = "原密码不正确"
                    field_errors["old_password"] = error
                else:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(new_password), session["user_id"]),
                    )
                    conn.execute(
                        "UPDATE users SET must_change_password = 0 WHERE id = ?",
                        (session["user_id"],),
                    )

            if error is None:
                session["must_change_password"] = 0
                flash("密码修改成功，请牢记新密码", "success")
                return redirect(url_for("index"))

        flash(error, "error")
        return render_template("change_password.html", field_errors=field_errors), 400

    return render_template("change_password.html", field_errors={})


# ------------------------------------------------------------ 管理员：用户 --


@auth_bp.route("/admin/users")
@role_required("admin")
def admin_users():
    keyword = (request.args.get("q") or "").strip()
    role_filter = (request.args.get("role") or "").strip()

    with _db() as conn:
        all_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, username, role, student_id, real_name, college,
                       must_change_password, created_at
                FROM users
                ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'teacher' THEN 1 ELSE 2 END, id
                """
            ).fetchall()
        ]

    users = all_rows
    if role_filter in ROLE_LABELS:
        users = [u for u in users if u["role"] == role_filter]
    if keyword:
        kw = keyword.lower()
        users = [
            u for u in users
            if kw in (u["username"] or "").lower()
            or kw in (u["real_name"] or "").lower()
            or kw in (u["student_id"] or "").lower()
            or kw in (u["college"] or "").lower()
        ]

    summary = {
        "total": len(all_rows),
        "shown": len(users),
        "student": sum(1 for u in all_rows if u["role"] == "student"),
        "teacher": sum(1 for u in all_rows if u["role"] == "teacher"),
        "admin": sum(1 for u in all_rows if u["role"] == "admin"),
    }

    return render_template(
        "admin_users.html",
        users=users,
        summary=summary,
        keyword=keyword,
        role_filter=role_filter,
    )


@auth_bp.route("/admin/users/<int:uid>/reset-password", methods=["POST"])
@role_required("admin")
def reset_password(uid: int):
    with _db() as conn:
        target = conn.execute(
            "SELECT id, username, real_name, student_id FROM users WHERE id = ?", (uid,)
        ).fetchone()

        if target is None:
            flash("用户不存在，可能已被删除", "error")
            return redirect(url_for("auth.admin_users"))

        new_password = _password_of_reset(target["student_id"])
        rule_hint = "学号后 6 位" if target["student_id"] else f"默认密码 {DEFAULT_RESET_PASSWORD}"
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?",
            (generate_password_hash(new_password), uid),
        )
        _notify(
            conn,
            uid,
            "密码已被管理员重置",
            f"您的登录密码已由管理员重置为{rule_hint}，请尽快登录并修改密码。",
        )
        target_name = target["real_name"]

    flash(
        f"已重置「{target_name}」的密码为{rule_hint}，并推送站内通知（请告知该用户登录后及时修改）",
        "success-sticky",
    )
    return redirect(url_for("auth.admin_users"))


@auth_bp.route("/admin/users/batch-reset-password", methods=["POST"])
@role_required("admin")
def batch_reset_password():
    """批量重置选中用户的密码，常驻提示结果便于管理员核对转述。"""
    raw_ids = request.form.getlist("user_ids")
    target_ids = sorted({int(val) for val in raw_ids if str(val).isdigit()})
    if not target_ids:
        flash("请先勾选至少一位需要重置密码的用户", "warning")
        return redirect(url_for("auth.admin_users"))

    placeholders = ",".join("?" for _ in target_ids)
    names: list[str] = []
    with _db() as conn:
        rows = conn.execute(
            f"SELECT id, real_name, student_id FROM users WHERE id IN ({placeholders})",
            target_ids,
        ).fetchall()
        for target in rows:
            new_password = _password_of_reset(target["student_id"])
            rule_hint = "学号后 6 位" if target["student_id"] else f"默认密码 {DEFAULT_RESET_PASSWORD}"
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?",
                (generate_password_hash(new_password), target["id"]),
            )
            _notify(
                conn,
                target["id"],
                "密码已被管理员重置",
                f"您的登录密码已由管理员重置为{rule_hint}，请尽快登录并修改密码。",
            )
            names.append(target["real_name"])

    if not names:
        flash("未找到可重置的有效账号", "error")
        return redirect(url_for("auth.admin_users"))

    preview = "、".join(names[:4]) + (f" 等 {len(names)} 人" if len(names) > 4 else "")
    flash(
        f"已批量重置 {len(names)} 个账号密码（{preview}）：学生为学号后 6 位，教职工为 {DEFAULT_RESET_PASSWORD}，已全部推送站内通知。",
        "success-sticky",
    )
    return redirect(url_for("auth.admin_users"))


# ------------------------------------------------------------ 管理员：名册 --


def _decode_csv(raw: bytes) -> str:
    """兼容 UTF-8 / UTF-8-SIG / GBK 三种常见编码。"""
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码，请另存为 UTF-8 或 GBK 后重试")


def _pick(row: list[str], index: dict[str, int], key: str) -> str:
    idx = index.get(key)
    if idx is None or idx >= len(row):
        return ""
    return (row[idx] or "").strip()


def _build_column_index(header: list[str]) -> dict[str, int]:
    index: dict[str, int] = {}
    for position, cell in enumerate(header):
        name = (cell or "").strip().lower()
        for key, aliases in CSV_HEADER_ALIASES.items():
            if name in {alias.lower() for alias in aliases} and key not in index:
                index[key] = position
    return index


@auth_bp.route("/admin/roster", methods=["GET", "POST"])
@role_required("admin")
def admin_roster():
    if request.method == "POST":
        action = request.form.get("action") or "add"

        if action == "import":
            _import_roster_csv()
        else:
            _add_roster_entry()

        return redirect(url_for("auth.admin_roster"))

    keyword = (request.args.get("q") or "").strip()
    with _db() as conn:
        if keyword:
            like = f"%{keyword}%"
            rows = conn.execute(
                """
                SELECT r.student_id, r.real_name, r.college,
                       (SELECT COUNT(*) FROM users u WHERE u.student_id = r.student_id) AS registered
                FROM student_roster r
                WHERE r.student_id LIKE ? OR r.real_name LIKE ? OR r.college LIKE ?
                ORDER BY r.student_id
                """,
                (like, like, like),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.student_id, r.real_name, r.college,
                       (SELECT COUNT(*) FROM users u WHERE u.student_id = r.student_id) AS registered
                FROM student_roster r
                ORDER BY r.student_id
                """
            ).fetchall()

        roster = [dict(row) for row in rows]
        total = conn.execute("SELECT COUNT(*) FROM student_roster").fetchone()[0]
        registered = sum(1 for item in roster if item["registered"])

    return render_template(
        "admin_roster.html",
        roster=roster,
        keyword=keyword,
        summary={"total": total, "shown": len(roster), "registered": registered},
    )


def _add_roster_entry() -> None:
    student_id = (request.form.get("student_id") or "").strip()
    real_name = (request.form.get("real_name") or "").strip()
    college = (request.form.get("college") or "").strip()

    if not STUDENT_ID_PATTERN.match(student_id):
        flash("学号格式不正确，应为 12 位纯数字", "error")
        return
    if not real_name or not college:
        flash("姓名与学院不能为空", "error")
        return

    with _db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM student_roster WHERE student_id = ?", (student_id,)
        ).fetchone()
        if exists:
            conn.execute(
                "UPDATE student_roster SET real_name = ?, college = ? WHERE student_id = ?",
                (real_name, college, student_id),
            )
            flash(f"名册中已存在学号 {student_id}，已更新为最新姓名与学院", "warning")
        else:
            conn.execute(
                "INSERT INTO student_roster (student_id, real_name, college) VALUES (?, ?, ?)",
                (student_id, real_name, college),
            )
            flash(f"已新增名册记录：{student_id} {real_name}", "success")


def _import_roster_csv() -> None:
    upload = request.files.get("csv_file")
    if upload is None or not (upload.filename or "").strip():
        flash("请选择要导入的 CSV 文件", "error")
        return

    raw = upload.read()
    if not raw:
        flash("上传的 CSV 文件是空的", "error")
        return

    try:
        text = _decode_csv(raw)
    except ValueError as exc:
        flash(str(exc), "error")
        return

    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader if any((cell or "").strip() for cell in row)]
    if not rows:
        flash("CSV 中没有可导入的数据行", "error")
        return

    header = rows[0]
    first_cell = (header[0] if header else "").strip().lower()
    has_header = first_cell in {"student_id", "学号"}
    index = _build_column_index(header) if has_header else {
        "student_id": 0,
        "real_name": 1,
        "college": 2,
    }
    data_rows = rows[1:] if has_header else rows

    created = updated = invalid = 0
    with _db() as conn:
        for row in data_rows:
            student_id = _pick(row, index, "student_id")
            real_name = _pick(row, index, "real_name")
            college = _pick(row, index, "college")

            if not STUDENT_ID_PATTERN.match(student_id) or not real_name or not college:
                invalid += 1
                continue

            exists = conn.execute(
                "SELECT 1 FROM student_roster WHERE student_id = ?", (student_id,)
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE student_roster SET real_name = ?, college = ? WHERE student_id = ?",
                    (real_name, college, student_id),
                )
                updated += 1
            else:
                conn.execute(
                    "INSERT INTO student_roster (student_id, real_name, college) VALUES (?, ?, ?)",
                    (student_id, real_name, college),
                )
                created += 1

    flash(
        f"CSV 导入完成：新增 {created} 条，更新 {updated} 条，跳过 {invalid} 条无效数据",
        "success" if created or updated else "error",
    )