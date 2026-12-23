"""跨角色答辩流程。只访问临时 Flask 应用，提交页面实际提供的表单。"""

import csv
import io
import sys
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path

import pytest
from flask import template_rendered

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db
from app import create_app
from projects import PROJECT_STATUS_LABELS


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "detect_ollama_model", lambda: "offline")
    uploads = tmp_path / "uploads"
    db_path = str(tmp_path / "defense.db")
    application = create_app(db_path)
    db.ensure_demo_uploads(str(uploads), db_path=db_path)
    assert Path(application.config["UPLOAD_DIR"]) == uploads
    application.config.update(TESTING=True)
    return application


@pytest.fixture
def conn(app):
    with closing(db.get_connection(app.config["DB_PATH"])) as connection:
        yield connection


class Page(HTMLParser):
    """从服务端 HTML 解析链接、POST 字段、选择项与提交按钮，不依赖样式或按钮文案。"""

    def __init__(self, response):
        super().__init__()
        assert response.status_code == 200, response.request.path
        self.path = response.request.path
        self.links = set()
        self.forms = []
        self.fields = None
        self.select = None
        self.html = response.text
        self.feed(self.html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "disabled" in a or "hidden" in a:
            return
        if tag == "a" and "href" in a:
            self.links.add(a["href"])
        if tag == "form" and a.get("method", "").lower() == "post":
            self.fields = {}
            self.forms.append((a.get("action") or self.path, self.fields))
        if self.fields is None:
            return
        if tag == "option" and self.select and a.get("value"):
            self.fields[self.select].append(a["value"])
        if tag in ("input", "textarea", "select", "button") and "name" in a:
            name = a["name"]
            values = self.fields.setdefault(name, [])
            if tag == "select":
                self.select = name
            if tag == "button" or a.get("type") in ("hidden", "submit"):
                values.append(a.get("value"))

    def handle_endtag(self, tag):
        if tag == "form":
            self.fields = None
        if tag == "select":
            self.select = None

    def follow(self, client, href):
        assert href in self.links, (self.path, href)
        return Page(client.get(href))

    def submit(self, client, target, **data):
        matches = [action for action, fields in self.forms
                   if (target is None or target == action)
                   and data.keys() <= fields.keys()
                   and all(not fields[k] or v in fields[k] for k, v in data.items())]
        assert len(matches) == 1, (self.path, target, self.forms)
        response = client.post(matches[0], data=data, follow_redirects=True)
        assert response.history, matches[0]
        return Page(response)


def login(app, role, student=None):
    client = app.test_client()
    page = Page(client.get("/login"))
    if student:
        sid, name = student
        username, password = "demo" + sid, "demo-pass-123"
        page = page.follow(client, "/register").submit(
            client, "/register", student_id=sid, real_name=name, username=username,
            password=password, confirm_password=password)
    else:
        username, password = next(user[:2] for user in db.DEMO_USERS if user[2] == role)
    home = page.submit(client, "/login", username=username, password=password)
    assert home.path == "/"
    return client


def students(app, conn):
    rows = conn.execute("""
        SELECT student_id, real_name FROM student_roster
        WHERE student_id NOT IN (SELECT student_id FROM users WHERE student_id IS NOT NULL)
          AND student_id NOT IN (SELECT student_id FROM project_members)
        ORDER BY student_id LIMIT 2
    """).fetchall()
    return [(login(app, "student", row), row["student_id"]) for row in rows]


def draft(leader, application):
    new = Page(leader.get("/")).follow(leader, "/projects/new")
    fields = next(fields for action, fields in new.forms if action == new.path)
    data = dict(batch_id=fields["batch_id"][0], category=fields["category"][0],
                title="校园照明,夜间能耗对照实验", budget_total="875.50",
                summary="按时段统计校园照明用电量，使用两栋楼进行对照实验，记录传感器读数和反馈，评估按需照明方案对用电成本和通行体验的影响。")
    page = new.submit(leader, new.path, **data, action="draft",
                      attachment=(io.BytesIO(application), "申报.pdf"))
    return page, data


def test_legacy_duplicate_invitations(app, conn):
    leader = login(app, "student")
    (guest, sid), (other, other_sid) = students(app, conn)
    first, data = draft(leader, b"first")
    second, _ = draft(leader, b"second")
    for page, target in [(first, sid), (second, sid), (second, other_sid)]:
        page.submit(leader, page.path + "/invite", student_id=target)
    with conn:
        # 模拟同一负责人、同名项目、不同收件人，旧消息无邀请编号。
        name = conn.execute("SELECT real_name FROM users JOIN projects ON users.id=projects.leader_id WHERE projects.id=?",
                            (second.path.split("/")[-1],)).fetchone()[0]
        body = f"{name} 邀请你加入项目《{data['title']}》，请前往通知中心处理。"
        assert conn.execute("""UPDATE notifications SET content=? WHERE title='收到组队邀请'
                               AND user_id IN (SELECT id FROM users WHERE student_id IN (?,?))""",
                            (body, sid, other_sid)).rowcount == 3

    def messages():
        return conn.execute("SELECT * FROM notifications WHERE content=? ORDER BY id", (body,)).fetchall()

    before = messages()
    mid = conn.execute("SELECT id FROM project_members WHERE project_id=? AND student_id=?",
                       (second.path.split("/")[-1], sid)).fetchone()[0]
    target = f"/invitations/{mid}/respond"
    assert other.post(target, data={"action": "accept"}).status_code == 403
    assert messages() == before
    Page(guest.get("/notifications")).submit(guest, target, action="reject")
    assert messages() == before
    assert guest.get(second.path).status_code == 403
    assert guest.get(first.path).status_code == 200
    assert guest.post(first.path + "/progress", data={"stage_title": "x", "content": "y"}).status_code == 403
    assert conn.execute("SELECT invite_status FROM project_members WHERE project_id=? AND student_id=?",
                        (second.path.split("/")[-1], other_sid)).fetchone()[0] == "pending"


def dashboard(app, admin):
    metrics = {}

    def capture(sender, template, context, **extra):
        if "kpi" in context:
            metrics.update(context["kpi"])

    with template_rendered.connected_to(capture, app):
        page = Page(admin.get("/")).follow(admin, "/admin/analytics")
    for key in ("budget", "used", "remaining"):
        assert app.jinja_env.filters["money"](metrics[key]) in page.html
    return page, metrics


def test_defense_flow(app, conn):
    leader = login(app, "student")
    teacher = login(app, "teacher")
    admin = login(app, "admin")
    (member, sid), (declined, declined_sid) = students(app, conn)
    _, baseline = dashboard(app, admin)
    files = sorted(Path(app.config["UPLOAD_DIR"]).glob("*.pdf"))
    application, report = (path.read_bytes() for path in files[:2])
    assert application != report
    page, data = draft(leader, application)
    url = page.path
    pid = url.split("/")[-1]

    def state(expected):
        row = conn.execute("SELECT status FROM projects WHERE id=?", (pid,)).fetchone()
        assert row[0] == expected

    state("draft")
    for guest, student_id, decision in [(member, sid, "accept"), (declined, declined_sid, "reject")]:
        page = page.submit(leader, url + "/invite", student_id=student_id)
        inbox = Page(guest.get("/")).follow(guest, "/notifications")
        result = inbox.submit(guest, None, action=decision)
        assert result.path == (url if decision == "accept" else inbox.path)
    assert declined.get(url).status_code == 403
    edit = page.follow(leader, url + "/edit")
    edit.submit(leader, edit.path, **data, action="submit")
    state("pending_review")

    review = Page(teacher.get("/")).follow(teacher, "/reviews").follow(teacher, url)
    assert url + "/attachment" in review.links
    with teacher.get(url + "/attachment") as response:
        assert response.data == application
    review.submit(teacher, url + "/review", decision="recommend", score="91", comment="对照方案完整，建议立项。")
    state("pending_approval")
    queue = Page(admin.get("/")).follow(admin, "/projects?status=pending_approval")
    queue.follow(admin, url).submit(admin, url + "/approve", decision="approve", note="经费核准")
    state("approved")

    team = Page(member.get("/")).follow(member, "/projects").follow(member, url)
    progress = dict(stage_title="现场测量", content="完成三天照度和用电量采样。")
    team.submit(member, url + "/progress", **progress)
    expense = dict(item_name="照度传感器", amount="136.75", receipt_note="R-042")
    assert declined.post(url + "/expenses", data=expense).status_code == 403
    detail = Page(leader.get("/")).follow(leader, "/projects").follow(leader, url)
    detail = detail.submit(leader, url + "/expenses", **expense)
    author = conn.execute("""SELECT student_id FROM progress_logs JOIN users ON users.id=author_id
                             WHERE project_id=? AND stage_title=?""", (pid, progress["stage_title"])).fetchone()
    assert author[0] == sid
    detail.submit(leader, url + "/final-submit", final_report=(io.BytesIO(report), "验收.pdf"))
    state("final_submitted")
    queue = Page(admin.get("/")).follow(admin, "/projects?status=final_submitted")
    final = queue.follow(admin, url)
    assert url + "/final-report" in final.links
    with admin.get(url + "/final-report") as response:
        assert response.data == report
    final.submit(admin, url + "/final-review", decision="pass", note="成果及经费核对通过")
    state("completed")

    for client in (leader, member, teacher, admin):
        archived = Page(client.get(url))
        assert not any(action.startswith(url + "/") for action, _ in archived.forms)
        assert url + "/edit" not in archived.links
    assert member.post(url + "/progress", data=progress).status_code == 400
    assert leader.post(url + "/expenses", data=expense).status_code == 400
    assert declined.get(url + "/final-report").status_code == 403
    assert conn.execute("SELECT COUNT(*) FROM progress_logs WHERE project_id=?", (pid,)).fetchone()[0] == 1
    state("completed")

    analytics, current = dashboard(app, admin)
    for key, delta in dict(total=1, approved=1, completed=1, budget=875.50, used=136.75, remaining=738.75).items():
        assert current[key] - baseline[key] == pytest.approx(delta)
    export, = [link for link in analytics.links if link.endswith(".csv")]
    assert member.get(export).status_code == 403
    response = admin.get(export)
    assert response.status_code == 200 and response.mimetype == "text/csv"
    rows = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert len(rows) == current["total"]
    row, = [row for row in rows if row["项目ID"] == pid]
    assert row["项目名称"] == data["title"] and row["项目类别"] == data["category"]
    leader_id = conn.execute("SELECT student_id FROM users JOIN projects ON users.id=projects.leader_id WHERE projects.id=?",
                             (pid,)).fetchone()[0]
    assert row["负责人学号"] == leader_id
    assert row["团队人数"] == "2" and row["当前状态"] == PROJECT_STATUS_LABELS["completed"]
    assert float(row["最新评审分"]) == 91
    assert [row[key] for key in ("批准预算(元)", "已用经费(元)", "剩余经费(元)")] == ["875.50", "136.75", "738.75"]


def test_student_workbench_reminder_destination(app, conn):
    student = login(app, "student")
    with conn:
        conn.execute("UPDATE notifications SET is_read=1")
    home = Page(student.get("/"))
    assert 'href="/projects/new">去申报体检' in home.html
    assert "/ai/qa" in home.links
    with conn:
        conn.execute("UPDATE batches SET is_active=0")
    closed = Page(student.get("/"))
    assert 'href="/ai/qa">政策答疑' in closed.html
    assert "去申报体检" not in closed.html
    with conn:
        conn.execute("""INSERT INTO notifications(user_id,title,content,is_read,created_at)
                        SELECT id,'测试提醒','待处理',0,CURRENT_TIMESTAMP FROM users WHERE role='student'""")
    assert 'href="/notifications">去处理' in student.get("/").text


def test_edit_shows_budget_limit_for_current_batch(app, conn):
    student = login(app, "student")
    with conn:
        conn.execute("UPDATE batches SET max_budget=7654.32 WHERE is_active=1")
    detail, data = draft(student, b"sample")
    with conn:
        conn.execute("UPDATE batches SET is_active=0 WHERE id=?", (data["batch_id"],))
    edit = detail.follow(student, detail.path + "/edit")
    assert 'data-limit="¥7,654.32"' in edit.html
    assert 'id="budget-limit" aria-live="polite">本批次单项资助上限 ¥7,654.32' in edit.html
    assert 'aria-describedby="budget-limit"' in edit.html


def test_initial_diagnostics_are_copy_only(app):
    from flask import before_render_template

    warning = "建议上传附件并补充项目背景。"

    def inject(sender, template, context, **extra):
        context.update(ai_advice=warning, ai_advice_mode="local")

    student = login(app, "student")
    with before_render_template.connected_to(inject, app):
        page = student.get("/projects/new").text
    assert warning in page and 'id="btn-copy-advice"' in page
    assert 'id="btn-append-advice"' not in page
    assert 'id="btn-summary-undo"' in page
