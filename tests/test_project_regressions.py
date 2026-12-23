"""项目协作、首页筛选和附件事务的独立回归测试。"""
import io
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import projects
from app import create_app
from db import get_connection, init_db


@pytest.fixture(scope="module")
def seed(tmp_path_factory):
    return init_db(str(tmp_path_factory.mktemp("seed") / "seed.db"))


@pytest.fixture
def app(seed, tmp_path):
    path = shutil.copyfile(seed, tmp_path / "test.db")
    application = create_app(str(path))
    application.config.update(TESTING=True, UPLOAD_DIR=str(tmp_path / "uploads"))
    return application


@pytest.fixture
def db(app):
    with closing(get_connection(app.config["DB_PATH"])) as conn:
        yield conn


def login(app, username="student1"):
    client = app.test_client()
    assert client.post("/login", data=dict(username=username, password="123456")).status_code == 302
    return client


def register(app, sid, name):
    return app.test_client().post("/register", data=dict(
        student_id=sid, real_name=name, username="user" + sid,
        password="123456", confirm_password="123456"))


def form(action="submit"):
    return dict(action=action, title="测试项目", batch_id="1", category="创新训练项目",
                summary="测试" * 40, budget_total="100",
                attachment=(io.BytesIO(b"original"), "sample.pdf"))


def create(client, action="submit"):
    response = client.post("/projects/new", data=form(action))
    assert response.status_code == 302
    return response.location


def invite(client, url, db):
    client.post(url + "/invite", data={"student_id": "202501020002"})
    mid = db.execute("SELECT id FROM project_members WHERE project_id=? AND invite_status='pending'",
                     (url.split("/")[-1],)).fetchone()[0]
    return f"/invitations/{mid}/respond"


def test_submitted_project_entry(app, db):
    leader = login(app)
    url = create(leader)
    assert f'action="{url}/invite"' in leader.get(url).text
    respond = invite(leader, url, db)
    other = login(app, "student2")
    assert f'action="{url}/invite"' not in other.get(url).text
    assert other.post(url + "/invite").status_code == 403
    assert leader.post(respond, data={"action": "accept"}).status_code == 403


def test_decline_and_notification_scope(app, db):
    leader, other = login(app), login(app, "student2")
    url = create(leader)
    respond = invite(leader, url, db)
    second = invite(leader, create(leader), db)
    assert f'action="{respond}"' in other.get("/notifications").text
    page = other.post(respond, data={"action": "reject"}, follow_redirects=True)
    assert page.status_code == 200 and page.request.path == "/notifications"
    assert respond not in page.text and second in page.text
    assert other.get(url).status_code == 403
    assert "1 / 5 人" in leader.get(url).text
    assert db.execute("SELECT count(*) FROM notifications WHERE title='收到组队邀请' AND is_read=0").fetchone()[0] == 1
    assert "测试项目" not in other.get("/").text


def test_registration_and_backfill(app, db):
    sid = "202501020007"
    assert register(app, sid, "错误姓名").status_code == 400
    assert db.execute("SELECT user_id FROM project_members WHERE student_id=?", (sid,)).fetchone()[0] is None
    assert register(app, sid, "陆明轩").status_code == 302
    pending = login(app, "user" + sid)
    path = re.search(r'action="(/invitations/\d+/respond)"', pending.get("/notifications").text)[1]
    assert pending.post(path, data={"action": "accept"}, follow_redirects=True).status_code == 200
    sid = "202501020003"
    assert register(app, sid, "王梓聪").status_code == 302
    pid, uid = db.execute("SELECT project_id,user_id FROM project_members WHERE student_id=?", (sid,)).fetchone()
    assert uid and login(app, "user" + sid).get(f"/projects/{pid}").status_code == 200
    with db:
        db.execute("UPDATE project_members SET user_id=NULL WHERE student_id=?", (sid,))
        db.execute("UPDATE project_members SET real_name='王梓聪' WHERE student_id='202501020004'")
    create_app(app.config["DB_PATH"])
    assert db.execute("SELECT user_id FROM project_members WHERE student_id=?", (sid,)).fetchone()[0] == uid
    assert db.execute("SELECT user_id FROM project_members WHERE student_id='202501020004'").fetchone()[0] is None


@pytest.mark.parametrize("status", ["completed", "rejected"])
def test_locked_invitation(app, db, status):
    leader, other = login(app), login(app, "student2")
    url = create(leader)
    path = invite(leader, url, db)
    with db:
        db.execute("UPDATE projects SET status=? WHERE id=?", (status, url.split("/")[-1]))
    assert path not in other.get("/notifications").text
    assert leader.post(url + "/invite").status_code == 400
    for action in ("accept", "reject"):
        assert other.post(path, data=dict(action=action)).status_code == 400
    assert db.execute("SELECT invite_status FROM project_members WHERE id=?", (path.split("/")[2],)).fetchone()[0] == "pending"


def test_approved_dashboard_link(app, db):
    former = login(app, "student2")
    assert "基于大模型的校园二手书循环交易平台" not in former.get("/").text
    assert former.get("/projects/1").status_code == 403
    assert former.get("/projects/1/attachment").status_code == 403
    assert former.get("/projects/2").status_code == 200

    # 蔡坤是两个预置项目的共同成员，注册后再验证跨状态的工作台统计。
    sid = "202501020004"
    assert register(app, sid, "蔡坤").status_code == 302
    client = login(app, "user" + sid)
    assert client.get("/projects/1").status_code == 200
    assert client.get("/projects/2").status_code == 200
    with db:
        db.execute("UPDATE projects SET status='completed' WHERE status='pending_review'")
    card = re.search(r'href="([^"]+)">\s*<div class="metric-pod-head">\s*<span class="metric-pod-label">已立项</span>.*?metric-pod-value">(\d+)', client.get("/").text, re.S)
    assert card[2] == "2"
    assert "当前 2 项" in client.get(card[1]).text
    assert "当前 1 项" in client.get("/projects?status=approved").text


@pytest.mark.parametrize("edit", [False, True])
def test_storage_failure(app, db, tmp_path, edit):
    client = login(app)
    url = create(client, "draft") + "/edit" if edit else "/projects/new"
    def snapshot():
        return [db.execute("SELECT * FROM " + table).fetchall()
                for table in ("projects", "project_members", "audit_logs")]
    before = snapshot()
    blocked = tmp_path / "file"
    blocked.write_bytes(b"occupied")
    app.config["UPLOAD_DIR"] = str(blocked)
    response = client.post(url, data={**form(), "title": "不能保存"})
    assert snapshot() == before
    assert response.status_code == 500 and "附件" in response.text and "不能保存" in response.text
    assert blocked.read_bytes() == b"occupied"


@pytest.mark.parametrize("respond", [True, False])
def test_archive_wins_write_race(app, db, monkeypatch, respond):
    leader, other = login(app), login(app, "student2")
    url = create(leader)
    if respond:
        path = invite(leader, url, db)
        client, data = other, {"action": "accept"}
    else:
        path = url + "/invite"
        client, data = leader, {"student_id": "202501020002"}
    before = db.execute("SELECT * FROM project_members").fetchall()
    writing = Event()

    def connection(path):
        conn = get_connection(path)
        conn.set_trace_callback(lambda sql: writing.set() if sql.startswith("BEGIN") else None)
        return conn

    monkeypatch.setattr(projects, "get_connection", connection)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db:
            db.execute("UPDATE projects SET status='completed' WHERE id=?", (url.split("/")[-1],))
            result = pool.submit(client.post, path, data=data)
            assert writing.wait(3)
        assert result.result(timeout=5).status_code == 400
    assert db.execute("SELECT * FROM project_members").fetchall() == before


def test_full_team_and_declined_seat(app, db):
    leader = login(app)
    url = create(leader)
    path = invite(leader, url, db)
    for suffix, name in [("3", "王梓聪"), ("4", "蔡坤"), ("5", "肖锴峰"), ("6", "樊剑松")]:
        sid = "20250102000" + suffix
        assert register(app, sid, name).status_code == 302
        page = leader.post(url + "/invite", data=dict(student_id=sid), follow_redirects=True)
    assert "5 / 5 人" in page.text and f'action="{url}/invite"' not in page.text
    assert db.execute("SELECT COUNT(*) FROM project_members WHERE project_id=?", (url.split("/")[-1],)).fetchone()[0] == 5
    login(app, "student2").post(path, data=dict(action="reject"))
    assert f'action="{url}/invite"' in leader.get(url).text


@pytest.mark.parametrize("edit", [True, False])
def test_database_failure_after_file_write(app, db, edit):
    client = login(app)
    url = create(client, "draft") + "/edit" if edit else "/projects/new"
    directory = Path(app.config["UPLOAD_DIR"])
    original = {p.name: p.read_bytes() for p in directory.glob("*")}
    before = db.execute("SELECT * FROM projects").fetchall()
    db.execute("""CREATE TRIGGER fail_attachment BEFORE UPDATE OF attachment_path ON projects
                  BEGIN SELECT RAISE(ABORT, 'attachment failure'); END""")
    assert client.post(url, data=form()).status_code == 500
    assert db.execute("SELECT * FROM projects").fetchall() == before
    assert {p.name: p.read_bytes() for p in directory.glob("*")} == original


def test_backfill_skips_unverified_and_archived_members(app, db):
    sid = "202501020003"
    with db:
        db.execute("UPDATE project_members SET real_name='同学' WHERE student_id=?", (sid,))
    assert register(app, sid, "王梓聪").status_code == 302
    with db:
        db.execute("UPDATE projects SET status='completed' WHERE status='pending_review'")
    assert register(app, "202501020007", "陆明轩").status_code == 302
    create_app(app.config["DB_PATH"])
    assert db.execute("""SELECT count(*) FROM project_members WHERE user_id IS NOT NULL
                         AND student_id IN ('202501020003','202501020007')""").fetchone()[0] == 0


def test_legacy_invitation_message(app, db):
    leader, other = login(app), login(app, "student2")
    url = create(leader)
    path = invite(leader, url, db)
    with db:
        db.execute("UPDATE notifications SET content=? WHERE title='收到组队邀请'",
                   ("郑梓健 邀请你加入项目《测试项目》，请前往通知中心处理。",))
    assert other.post(path, data=dict(action="accept")).location == url
    assert db.execute("SELECT is_read FROM notifications WHERE title='收到组队邀请'").fetchone()[0] == 1
    assert "请前往通知中心处理" not in other.get("/notifications").text
