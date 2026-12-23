"""流程并发与结题只读守卫回归测试。

全部用例使用 tmp_path 临时 SQLite 库与临时 UPLOAD_DIR，不触碰
data/dachuang.db、uploads/ 或运行中的服务；并发用例通过本机临时端口
启动独立 WSGI 服务，验证 SQLite 写事务串行化效果。
"""

from __future__ import annotations

import http.client
import io
import sys
import threading
import urllib.parse
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from db import get_connection  # noqa: E402
import workflow  # noqa: E402
from workflow import _write_tx  # noqa: E402

SUMMARY = (
    "针对校园实验室预约冲突多、设备闲置率高的现状，本项目拟构建统一的实验室预约与设备调度系统。"
    "研究内容包括时段冲突检测模型、优先级排队策略与设备使用统计看板；技术路线为需求调研、原型开发、"
    "联调测试与两周试点。预期成果为一套可运行的预约调度系统与一份试点分析报告，目标是把平均等待时间"
    "压缩到十分钟以内，并明显提高设备利用率。"
)
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
PROJECT_TITLE = "实验室预约与设备调度系统"


@pytest.fixture()
def app(tmp_path):
    """每个用例独立的临时库与上传目录。"""
    db_path = tmp_path / "workflow_guards.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    application = create_app(str(db_path))
    application.config.update(
        TESTING=True,
        PROPAGATE_EXCEPTIONS=False,
        UPLOAD_DIR=str(upload_dir),
    )
    return application


def client_as(app, username: str, password: str = "123456"):
    client = app.test_client()
    resp = client.post("/login", data={"username": username, "password": password})
    assert resp.status_code == 302, f"{username} 登录失败: {resp.status_code}"
    return client


def rows(app, sql: str, params=()):
    conn = get_connection(app.config["DB_PATH"])
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def scalar(app, sql: str, params=()):
    conn = get_connection(app.config["DB_PATH"])
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def active_batch(app) -> dict:
    return rows(app, "SELECT * FROM batches WHERE is_active = 1 ORDER BY id LIMIT 1")[0]


def create_project(client, app, budget: str = "100") -> int:
    data = {
        "action": "submit",
        "batch_id": str(active_batch(app)["id"]),
        "title": PROJECT_TITLE,
        "category": "创新训练项目",
        "summary": SUMMARY,
        "budget_total": budget,
    }
    resp = client.post(
        "/projects/new", data=data, content_type="multipart/form-data", follow_redirects=False
    )
    assert resp.status_code == 302, resp.get_data(as_text=True)[:500]
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def approved_project(app, client, budget: str = "100") -> int:
    pid = create_project(client, app, budget=budget)
    teacher = client_as(app, "teacher1")
    resp = teacher.post(
        f"/projects/{pid}/review",
        data={"score": "90", "comment": "选题贴合校园实际，技术路线清晰，同意推荐立项。", "decision": "recommend"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    admin = client_as(app, "admin", "admin123")
    resp = admin.post(
        f"/projects/{pid}/approve",
        data={"decision": "approve", "note": "准予立项"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "approved"
    return pid


def test_empty_reject_reason_returns_readable_400_and_keeps_status(app):
    """空/纯空白拒绝理由：返回可读 400，不改状态、不写审计与通知。"""
    student = client_as(app, "student1")
    pid = create_project(student, app)
    teacher = client_as(app, "teacher1")
    review_resp = teacher.post(
        f"/projects/{pid}/review",
        data={"score": "88", "comment": "推荐立项，请补充预算依据。", "decision": "recommend"},
        follow_redirects=True,
    )
    assert review_resp.status_code == 200
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "pending_approval"

    admin = client_as(app, "admin", "admin123")
    audit_before = scalar(app, "SELECT COUNT(*) FROM audit_logs WHERE project_id = ?", (pid,))
    notification_before = scalar(app, "SELECT COUNT(*) FROM notifications")

    for blank in ("", "   "):
        resp = admin.post(
            f"/projects/{pid}/approve",
            data={"decision": "reject", "note": blank},
        )
        assert resp.status_code == 400
        body = resp.get_data(as_text=True)
        assert "必须填写拒绝理由" in body
        assert "text/html" in resp.headers.get("Content-Type", "")
        assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "pending_approval"
        assert scalar(app, "SELECT COUNT(*) FROM audit_logs WHERE project_id = ?", (pid,)) == audit_before
        assert scalar(app, "SELECT COUNT(*) FROM notifications") == notification_before

    reason = "技术方案成熟度不足，请补充实验数据后重新申报。"
    ok = admin.post(
        f"/projects/{pid}/approve",
        data={"decision": "reject", "note": reason},
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "rejected"
    leader_notes = rows(
        app,
        "SELECT content FROM notifications WHERE user_id = (SELECT leader_id FROM projects WHERE id = ?) ORDER BY id DESC",
        (pid,),
    )
    assert any(reason in item["content"] for item in leader_notes)


def test_over_budget_reports_exact_difference_and_preserves_balance(app):
    """超支拦截要明确剩余金额与超支差额，且不改变支出台账。"""
    student = client_as(app, "student1")
    pid = approved_project(app, student, budget="100")
    first = student.post(
        f"/projects/{pid}/expenses",
        data={"item_name": "首批材料费", "amount": "60", "receipt_note": "首笔"},
        follow_redirects=True,
    )
    assert first.status_code == 200
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == 1

    resp = student.post(
        f"/projects/{pid}/expenses",
        data={"item_name": "超额设备费", "amount": "60", "receipt_note": "应被拦截"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    text = resp.get_data(as_text=True)
    assert "剩余仅 ¥40.00" in text
    assert "超支 ¥20.00" in text
    assert "已拦截未入库" in text
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == 1
    used = float(
        scalar(app, "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?", (pid,))
    )
    assert round(used, 2) == 60.0
    assert round(used + (100.0 - used), 2) == 100.0


def test_write_tx_rolls_back_on_error(app):
    """事务中途异常必须回滚，不留下半写入数据。"""
    with app.app_context():
        with pytest.raises(RuntimeError, match="boom"):
            with _write_tx() as conn:
                conn.execute(
                    "INSERT INTO system_settings (key, value) VALUES (?, ?)",
                    ("rollback_probe", "1"),
                )
                raise RuntimeError("boom")
    assert scalar(app, "SELECT COUNT(*) FROM system_settings WHERE key = 'rollback_probe'") == 0


def test_completed_project_is_read_only_for_workflow_guards(app):
    """结题待验收与验收归档后，进度/经费/评审/撤回/终审全部被拦截。"""
    student = client_as(app, "student1")
    teacher = client_as(app, "teacher1")
    admin = client_as(app, "admin", "admin123")
    pid = approved_project(app, student, budget="100")

    assert student.post(
        f"/projects/{pid}/progress",
        data={"stage_title": "阶段一", "content": "完成需求调研与原型设计"},
        follow_redirects=True,
    ).status_code == 200
    assert student.post(
        f"/projects/{pid}/expenses",
        data={"item_name": "调研材料费", "amount": "30"},
        follow_redirects=True,
    ).status_code == 200

    submitted = student.post(
        f"/projects/{pid}/final-submit",
        data={"final_report": (io.BytesIO(PDF_BYTES), "结题报告.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert submitted.status_code == 200
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "final_submitted"

    for client, path, data in (
        (student, f"/projects/{pid}/progress", {"stage_title": "补记", "content": "不应写入"}),
        (student, f"/projects/{pid}/expenses", {"item_name": "补记", "amount": "10"}),
        (teacher, f"/projects/{pid}/review", {"score": "85", "comment": "不应写入", "decision": "recommend"}),
    ):
        blocked = client.post(path, data=data, follow_redirects=True)
        assert blocked.status_code == 400

    accepted = admin.post(
        f"/projects/{pid}/final-review",
        data={"decision": "pass", "note": "结题材料齐全"},
        follow_redirects=True,
    )
    assert accepted.status_code == 200
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "completed"

    snapshot = {
        "project": rows(app, "SELECT status, title, summary, budget_total, attachment_path, final_report_path FROM projects WHERE id = ?", (pid,))[0],
        "progress": scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,)),
        "expenses": scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)),
        "expense_sum": scalar(app, "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?", (pid,)),
        "reviews": scalar(app, "SELECT COUNT(*) FROM reviews WHERE project_id = ?", (pid,)),
        "audits": scalar(app, "SELECT COUNT(*) FROM audit_logs WHERE project_id = ?", (pid,)),
        "notifications": scalar(app, "SELECT COUNT(*) FROM notifications"),
    }

    attempts = [
        (student, f"/projects/{pid}/progress", {"stage_title": "归档后补记", "content": "不应写入"}, "form"),
        (student, f"/projects/{pid}/expenses", {"item_name": "归档后支出", "amount": "10"}, "form"),
        (teacher, f"/projects/{pid}/review", {"score": "95", "comment": "归档后评审", "decision": "recommend"}, "form"),
        (teacher, f"/projects/{pid}/review/withdraw", {}, "form"),
        (admin, f"/projects/{pid}/approve", {"decision": "approve", "note": "归档后终审"}, "form"),
        (admin, f"/projects/{pid}/approve/withdraw", {}, "form"),
        (admin, f"/projects/{pid}/final-review", {"decision": "pass", "note": "归档后重复验收"}, "form"),
        (student, f"/projects/{pid}/final-submit", {"final_report": (io.BytesIO(PDF_BYTES), "重复结题.pdf")}, "multipart"),
    ]
    for client, path, data, kind in attempts:
        if kind == "multipart":
            resp = client.post(path, data=data, content_type="multipart/form-data")
        else:
            resp = client.post(path, data=data)
        assert resp.status_code == 400, f"{path} 应返回 400，实际 {resp.status_code}"
        assert "text/html" in resp.headers.get("Content-Type", "")

    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "completed"
    assert rows(app, "SELECT status, title, summary, budget_total, attachment_path, final_report_path FROM projects WHERE id = ?", (pid,))[0] == snapshot["project"]
    assert scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,)) == snapshot["progress"]
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == snapshot["expenses"]
    assert scalar(app, "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?", (pid,)) == snapshot["expense_sum"]
    assert scalar(app, "SELECT COUNT(*) FROM reviews WHERE project_id = ?", (pid,)) == snapshot["reviews"]
    assert scalar(app, "SELECT COUNT(*) FROM audit_logs WHERE project_id = ?", (pid,)) == snapshot["audits"]
    assert scalar(app, "SELECT COUNT(*) FROM notifications") == snapshot["notifications"]


def _http_login_cookie(port: int, username: str, password: str) -> str:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    form = urllib.parse.urlencode({"username": username, "password": password})
    try:
        conn.request(
            "POST",
            "/login",
            body=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp = conn.getresponse()
        resp.read()
        cookies = [
            value.split(";", 1)[0]
            for key, value in resp.getheaders()
            if key.lower() == "set-cookie"
        ]
    finally:
        conn.close()
    session = next((c for c in cookies if c.startswith("session=")), None)
    assert session, f"登录未返回 session cookie: {cookies}"
    return session


def test_concurrent_expenses_100_requests_only_one_succeeds(app):
    """余额 100 元，100 个并发请求各 60 元：仅 1 笔成功、无 500。"""
    student = client_as(app, "student1")
    pid = approved_project(app, student, budget="100")

    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        cookie = _http_login_cookie(port, "student1", "123456")
        request_count = 100
        barrier = threading.Barrier(request_count)

        def post_expense(_: int):
            barrier.wait(timeout=30)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            body = urllib.parse.urlencode(
                {"item_name": "并发设备费", "amount": "60", "receipt_note": "并发验证"}
            )
            try:
                conn.request(
                    "POST",
                    f"/projects/{pid}/expenses",
                    body=body,
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Cookie": cookie,
                    },
                )
                resp = conn.getresponse()
                resp.read()
                return resp.status
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=request_count) as pool:
            statuses = list(pool.map(post_expense, range(request_count)))
    finally:
        server.shutdown()
        server_thread.join(timeout=15)
        server.server_close()

    assert len(statuses) == request_count
    assert statuses.count(500) == 0, f"并发请求出现 500: {statuses}"
    assert all(code in (302, 400, 409) for code in statuses), statuses
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == 1
    used = float(
        scalar(app, "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE project_id = ?", (pid,))
    )
    assert round(used, 2) == 60.0
    assert scalar(app, "SELECT status FROM projects WHERE id = ?", (pid,)) == "approved"
    assert scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,)) == 0


def _report_data(content=PDF_BYTES):
    return {"final_report": (io.BytesIO(content), "结题报告.pdf")}


@pytest.mark.parametrize("failure", ["collision", "partial", "statement", "commit"])
def test_report_resubmission_failure_preserves_previous_files(app, monkeypatch, failure):
    student = client_as(app, "student1")
    admin = client_as(app, "admin", "admin123")
    pid = approved_project(app, student)
    url = f"/projects/{pid}"
    assert student.post(url + "/final-submit", data=_report_data()).status_code == 302
    assert admin.post(url + "/final-review", data={"decision": "return"}).status_code == 302
    directory = Path(app.config["UPLOAD_DIR"])

    def snapshot():
        return (
            rows(app, "SELECT * FROM projects WHERE id=?", (pid,)),
            rows(app, "SELECT * FROM audit_logs WHERE project_id=? ORDER BY id", (pid,)),
            rows(app, "SELECT * FROM notifications ORDER BY id"),
            {path.name: path.read_bytes() for path in directory.iterdir()},
        )

    before = snapshot()
    if failure == "collision":
        # 让独占创建遇到原文件，检查失败处理不会截断或误删原报告。
        from types import SimpleNamespace
        import projects
        original = Path(before[0][0]["final_report_path"]).stem
        monkeypatch.setattr(projects, "uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=original)))
    elif failure == "partial":
        import projects

        class BrokenFile(io.FileIO):
            def write(self, content):
                super().write(content[:8])
                raise OSError("disk full")

        monkeypatch.setattr(projects, "open", BrokenFile, raising=False)
    else:
        with closing(get_connection(app.config["DB_PATH"])) as conn:
            if failure == "statement":
                conn.execute("""CREATE TRIGGER reject_notification BEFORE INSERT ON notifications
                                BEGIN SELECT RAISE(ABORT, 'notification failed'); END""")
            else:
                # 所有 SQL 都成功，到 COMMIT 时才因延迟外键失败。
                conn.executescript("""
                    CREATE TABLE probe (pid INTEGER REFERENCES projects(id) DEFERRABLE INITIALLY DEFERRED);
                    CREATE TRIGGER reject_commit AFTER INSERT ON notifications
                    BEGIN INSERT INTO probe VALUES (-1); END;
                """)
    response = student.post(url + "/final-submit", data=_report_data(PDF_BYTES + b"new"))
    assert response.status_code == 500
    assert snapshot() == before
    assert "结题报告" in response.text
    with student.get(url + "/final-report") as download:
        assert download.data == PDF_BYTES


@pytest.mark.parametrize("archive", [False, True])
def test_pending_writers_recheck_status_after_final_transition(app, monkeypatch, archive):
    """真实提交或归档占有写锁期间，重复提交与支出排队，取得锁后必须重读状态。"""
    student = client_as(app, "student1")
    pid = approved_project(app, student)
    url = f"/projects/{pid}"
    if archive:
        assert student.post(url + "/final-submit", data=_report_data()).status_code == 302
    actor = client_as(app, "admin", "admin123") if archive else student
    uploader, spender = [client_as(app, "student1") for _ in range(2)]
    transition = threading.Event()
    waiting = threading.Barrier(3, timeout=8)
    hook = "_notify_members" if archive else "_notify_admins"
    notify = getattr(workflow, hook)

    def pause(*args):
        notify(*args)
        transition.set()
        waiting.wait()

    def connect(path):
        conn = get_connection(path)
        if transition.is_set():
            conn.set_trace_callback(lambda sql: waiting.wait() if sql == "BEGIN IMMEDIATE" else None)
        return conn

    monkeypatch.setattr(workflow, hook, pause)
    monkeypatch.setattr(workflow, "get_connection", connect)
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(actor.post, url + ("/final-review" if archive else "/final-submit"),
                            data={"decision": "pass"} if archive else _report_data())
        assert transition.wait(8)
        repeat = pool.submit(uploader.post, url + "/final-submit", data=_report_data(b"repeat"))
        expense = pool.submit(spender.post, url + "/expenses", data={"item_name": "补记", "amount": "10"})
        assert first.result().status_code == 302
        assert repeat.result().status_code == expense.result().status_code == 400

    assert scalar(app, "SELECT status FROM projects WHERE id=?", (pid,)) == (
        "completed" if archive else "final_submitted")
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id=?", (pid,)) == 0
    assert [path.read_bytes() for path in Path(app.config["UPLOAD_DIR"]).iterdir()] == [PDF_BYTES]
