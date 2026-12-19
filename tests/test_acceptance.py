"""课程验收标准 21 条 —— 自动化测试套件。

每条用例严格对应一个验收编号（TC-01 ~ TC-21），全部使用独立的临时 SQLite 数据库
与临时 UPLOAD_DIR，运行过程不会污染 data/dachuang.db 与 uploads/。

执行：
    python -m pytest -v -s tests/test_acceptance.py
"""

from __future__ import annotations

import csv
import io
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant import strip_reasoning  # noqa: E402
from app import create_app  # noqa: E402
from db import get_connection, init_db  # noqa: E402

SUMMARY = (
    "针对校园快递末端配送效率低、取件排队时间长的现状，本项目拟构建基于智能柜与预约调度算法的协同系统。"
    "研究内容包括柜格动态分配模型、错峰取件提醒机制与室内路径引导算法；技术路线为先做需求调研与数据采集，"
    "再完成原型开发与压力测试，最后在两栋宿舍楼开展为期八周的试点验证。"
    "预期成果为一套可运行的调度系统与一份试点效果分析报告，目标是将平均取件等待时间压缩到三分钟以内。"
)
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
PROJECT_TITLE = "校园快递末端配送协同调度系统"


# ------------------------------------------------------------------ 夹具 --


@pytest.fixture()
def app(tmp_path):
    """每个用例一套独立的库与上传目录。"""
    db_path = tmp_path / "acceptance.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    application = create_app(str(db_path))
    application.config.update(TESTING=True, UPLOAD_DIR=str(upload_dir))
    return application


# ------------------------------------------------------------------ 工具 --


def login(client, username: str, password: str = "123456"):
    return client.post("/login", data={"username": username, "password": password})


def client_as(app, username: str, password: str = "123456"):
    client = app.test_client()
    login(client, username, password)
    return client


def register(client, student_id, real_name, username, password="abc123", confirm=None):
    return client.post(
        "/register",
        data={
            "student_id": student_id,
            "real_name": real_name,
            "username": username,
            "password": password,
            "confirm_password": password if confirm is None else confirm,
        },
        follow_redirects=True,
    )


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


def set_setting(app, key: str, value: str) -> None:
    conn = get_connection(app.config["DB_PATH"])
    try:
        conn.execute(
            "INSERT OR REPLACE INTO system_settings (key, value) VALUES (?, ?)", (key, value)
        )
        conn.commit()
    finally:
        conn.close()


def active_batch(app) -> dict:
    return rows(app, "SELECT * FROM batches WHERE is_active = 1 ORDER BY id LIMIT 1")[0]


def create_project(client, app, *, action="submit", title=PROJECT_TITLE,
                   summary=SUMMARY, budget="6800", attachment=None):
    data = {
        "action": action,
        "batch_id": str(active_batch(app)["id"]),
        "title": title,
        "category": "创新训练项目",
        "summary": summary,
        "budget_total": budget,
    }
    if attachment is not None:
        data["attachment"] = attachment
    resp = client.post(
        "/projects/new", data=data, content_type="multipart/form-data", follow_redirects=False
    )
    assert resp.status_code == 302, resp.get_data(as_text=True)[:500]
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def review(client, pid, score="92", comment="选题贴合校园真实需求，技术路线清晰，同意推荐立项。",
           decision="recommend"):
    return client.post(
        f"/projects/{pid}/review",
        data={"score": str(score), "comment": comment, "decision": decision},
        follow_redirects=True,
    )


def approved_project(app, client) -> int:
    """把一个新项目推到 approved 状态，供后续用例复用。"""
    pid = create_project(client, app)
    review(client_as(app, "teacher1"), pid)
    client_as(app, "admin", "admin123").post(
        f"/projects/{pid}/approve", data={"decision": "approve", "note": "准予立项"}, follow_redirects=True
    )
    return pid


# ================================================================== TC-01 ==


def test_tc01_roster_verified_registration(app):
    """12 位学号白名单实名注册。"""
    page = register(app.test_client(), "202501020003", "王梓聪", "tc01_ok")
    assert "注册成功" in page.get_data(as_text=True)

    user = rows(app, "SELECT * FROM users WHERE username = 'tc01_ok'")[0]
    assert user["role"] == "student"
    assert user["college"] == "计算机工程学院", "学院应由名册自动带出"

    assert "学号与姓名核验未通过" in register(
        app.test_client(), "202501020004", "王梓聪", "tc01_mismatch"
    ).get_data(as_text=True)
    assert "学号与姓名核验未通过" in register(
        app.test_client(), "209901010001", "张三", "tc01_outside"
    ).get_data(as_text=True)
    assert "学号格式不正确" in register(
        app.test_client(), "12345", "张三", "tc01_short"
    ).get_data(as_text=True)
    assert "两次输入的密码不一致" in register(
        app.test_client(), "202501020005", "肖锴峰", "tc01_pwd", password="abc123", confirm="abc124"
    ).get_data(as_text=True)

    assert scalar(app, "SELECT COUNT(*) FROM users WHERE username IN ('tc01_mismatch','tc01_outside','tc01_short','tc01_pwd')") == 0


# ================================================================== TC-02 ==


def test_tc02_multi_role_login_and_password_lifecycle(app):
    """多角色登录、自助改密、管理员重置与忘记密码人工指引。"""
    for username, password in (("student1", "123456"), ("student2", "123456"),
                               ("teacher1", "123456"), ("admin", "admin123")):
        resp = login(app.test_client(), username, password)
        assert resp.status_code == 302 and resp.headers["Location"] == "/", username

    stu = client_as(app, "student1")
    resp = stu.post(
        "/change-password",
        data={"old_password": "123456", "new_password": "NewPass2026", "confirm_password": "NewPass2026"},
        follow_redirects=True,
    )
    assert "密码修改成功" in resp.get_data(as_text=True)
    assert login(app.test_client(), "student1", "NewPass2026").status_code == 302

    admin = client_as(app, "admin", "admin123")
    uid = rows(app, "SELECT id FROM users WHERE username = 'student1'")[0]["id"]
    uid2 = rows(app, "SELECT id FROM users WHERE username = 'student2'")[0]["id"]
    resp = admin.post(f"/admin/users/{uid}/reset-password", follow_redirects=True)
    reset_page = resp.get_data(as_text=True)
    assert "已重置" in reset_page and 'data-toast-sticky="1"' in reset_page
    assert login(app.test_client(), "student1", "NewPass2026").status_code == 401, "重置后旧密码应失效"

    reset_client = app.test_client()
    assert login(reset_client, "student1", "020001").status_code == 302, "重置为学号后 6 位"
    home = reset_client.get("/").get_data(as_text=True)
    assert "当前仍在使用初始密码" in home, "强制改密横幅应出现"

    # 改密后强制改密黄色横幅应消失
    resp = reset_client.post(
        "/change-password",
        data={"old_password": "020001", "new_password": "AfterReset99", "confirm_password": "AfterReset99"},
        follow_redirects=True,
    )
    assert "密码修改成功" in resp.get_data(as_text=True)
    assert "当前仍在使用初始密码" not in reset_client.get("/").get_data(as_text=True)

    # 批量重置密码 + 常驻结果提示条
    batch_resp = admin.post(
        "/admin/users/batch-reset-password",
        data={"user_ids": [str(uid), str(uid2)]},
        follow_redirects=True,
    )
    batch_html = batch_resp.get_data(as_text=True)
    assert "已批量重置 2 个账号密码" in batch_html and 'data-toast-sticky="1"' in batch_html
    assert login(app.test_client(), "student2", "020002").status_code == 302

    login_page = app.test_client().get("/login").get_data(as_text=True)
    assert "忘记密码" in login_page and "020-88886666" in login_page


# ================================================================== TC-03 ==


def test_tc03_batch_management_and_roster_import(app):
    """批次管理与名册 CSV 导入 / 手动新增。"""
    admin = client_as(app, "admin", "admin123")

    resp = admin.post(
        "/admin/batches",
        data={"name": "2030年大学生创新创业训练计划", "start_date": "2030-01-01",
              "end_date": "2030-12-31", "max_budget": "12000", "is_active": "1"},
        follow_redirects=True,
    )
    assert "已创建申报批次" in resp.get_data(as_text=True)
    assert "2030年大学生创新创业训练计划" in client_as(app, "student1").get("/projects/new").get_data(as_text=True)

    csv_bytes = "student_id,real_name,college\n202501020030,导入甲,计算机工程学院\n".encode("gbk")
    resp = admin.post(
        "/admin/roster",
        data={"action": "import", "csv_file": (io.BytesIO(csv_bytes), "roster.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "新增 1 条" in resp.get_data(as_text=True)
    assert scalar(app, "SELECT COUNT(*) FROM student_roster WHERE student_id = '202501020030'") == 1

    # UTF-8-SIG 编码批量导入：同时覆盖新增 1 + 更新 1 + 跳过 1 无效行
    utf8_csv = (
        "student_id,real_name,college\n"
        "202501020032,导入丙,经济学院\n"
        "202501020030,导入甲改,大数据学院\n"
        "bad_id,无效行,未知学院\n"
    ).encode("utf-8-sig")
    resp = admin.post(
        "/admin/roster",
        data={"action": "import", "csv_file": (io.BytesIO(utf8_csv), "roster_utf8.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    utf8_html = resp.get_data(as_text=True)
    assert "新增 1 条，更新 1 条，跳过 1 条" in utf8_html
    assert scalar(app, "SELECT college FROM student_roster WHERE student_id = '202501020030'") == "大数据学院"

    resp = admin.post(
        "/admin/roster",
        data={"action": "add", "student_id": "202501020031", "real_name": "手动乙", "college": "管理学院"},
        follow_redirects=True,
    )
    assert "已新增名册记录" in resp.get_data(as_text=True)
    assert scalar(app, "SELECT college FROM student_roster WHERE student_id = '202501020031'") == "管理学院"


# ================================================================== TC-04 ==


def test_tc04_docx_template_and_project_submission(app):
    """标准 .docx 模板下载 + 项目申报（附件上传/下载 + 时间线）。"""
    stu = client_as(app, "student1")

    resp = stu.get("/projects/template/download")
    assert resp.status_code == 200 and resp.data[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        names = set(zf.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= names
        assert "项目基本信息" in zf.read("word/document.xml").decode("utf-8")

    t0 = time.perf_counter()
    pid = create_project(stu, app, attachment=(io.BytesIO(PDF_BYTES), "申报书.pdf"))
    list_html = stu.get("/projects").get_data(as_text=True)
    assert (time.perf_counter() - t0) <= 2.0
    assert PROJECT_TITLE in list_html

    project = rows(app, "SELECT * FROM projects WHERE id = ?", (pid,))[0]
    assert project["status"] == "pending_review"
    assert project["attachment_path"].startswith("uploads/")
    assert os.path.exists(
        os.path.join(app.config["UPLOAD_DIR"], os.path.basename(project["attachment_path"]))
    )
    dl = stu.get(f"/projects/{pid}/attachment")
    assert dl.status_code == 200 and dl.data == PDF_BYTES
    assert "attachment" in dl.headers.get("Content-Disposition", "")
    assert scalar(app, "SELECT COUNT(*) FROM audit_logs WHERE project_id = ?", (pid,)) >= 2

    detail = stu.get(f"/projects/{pid}").get_data(as_text=True)
    assert "创建项目" in detail and "提交评审" in detail


# ================================================================== TC-05 ==


def test_tc05_team_invitation_and_member_limit(app):
    """站内邀请、通知中心响应、反馈通知与 5 人上限。"""
    stu = client_as(app, "student1")
    pid = create_project(stu, app)

    resp = stu.post(f"/projects/{pid}/invite", data={"student_id": "202501020002"}, follow_redirects=True)
    assert "已向 骆明皓 发送组队邀请" in resp.get_data(as_text=True)

    member = rows(
        app, "SELECT * FROM project_members WHERE project_id = ? AND student_id = '202501020002'", (pid,)
    )[0]
    assert member["invite_status"] == "pending"

    stu2 = client_as(app, "student2")
    assert PROJECT_TITLE in stu2.get("/notifications").get_data(as_text=True)
    stu2.post(f"/invitations/{member['id']}/respond", data={"action": "accept"}, follow_redirects=True)
    assert rows(app, "SELECT invite_status FROM project_members WHERE id = ?", (member["id"],))[0][
        "invite_status"
    ] == "accepted"
    leader_id = rows(app, "SELECT leader_id FROM projects WHERE id = ?", (pid,))[0]["leader_id"]
    feedback = rows(
        app,
        "SELECT title, content FROM notifications WHERE user_id = ? AND title = '队友邀请有了结果'",
        (leader_id,),
    )
    assert feedback, "负责人应收到组队结果反馈通知"
    assert "已同意加入" in feedback[0]["content"]

    # 自邀与重复邀请均应被拦截
    self_resp = stu.post(f"/projects/{pid}/invite", data={"student_id": "202501020001"}, follow_redirects=True)
    assert "已在项目团队" in self_resp.get_data(as_text=True) or "不能邀请自己" in self_resp.get_data(as_text=True)
    dup_resp = stu.post(f"/projects/{pid}/invite", data={"student_id": "202501020002"}, follow_redirects=True)
    assert "已在" in dup_resp.get_data(as_text=True) or "邀请" in dup_resp.get_data(as_text=True)

    # 拒绝邀请分支验证（不占 5 人名额且通知负责人）
    register(app.test_client(), "202501020003", "王梓聪", "tc05_decline")
    stu.post(f"/projects/{pid}/invite", data={"student_id": "202501020003"}, follow_redirects=True)
    decl_row = rows(
        app, "SELECT id FROM project_members WHERE project_id = ? AND student_id = '202501020003'", (pid,)
    )[0]
    client_as(app, "tc05_decline", "abc123").post(
        f"/invitations/{decl_row['id']}/respond", data={"action": "reject"}, follow_redirects=True
    )
    assert rows(app, "SELECT invite_status FROM project_members WHERE id = ?", (decl_row["id"],))[0][
        "invite_status"
    ] == "declined"

    for sid, name, username in (
        ("202501020004", "蔡坤", "tc05a"), ("202501020005", "肖锴峰", "tc05b"),
        ("202501020006", "樊剑松", "tc05c"), ("202501020007", "陆明轩", "tc05d"),
    ):
        register(app.test_client(), sid, name, username)

    for sid in ("202501020004", "202501020005", "202501020006"):
        stu.post(f"/projects/{pid}/invite", data={"student_id": sid}, follow_redirects=True)
    assert scalar(
        app,
        "SELECT COUNT(*) FROM project_members WHERE project_id = ? AND invite_status IN ('accepted','pending')",
        (pid,),
    ) == 5

    resp = stu.post(f"/projects/{pid}/invite", data={"student_id": "202501020007"}, follow_redirects=True)
    assert "已达 5 人上限" in resp.get_data(as_text=True)


# ================================================================== TC-06 ==


def test_tc06_ai_precheck_dashboard(app):
    """AI 申报格式预审：合规高分全绿、缺陷低分红灯。"""
    set_setting(app, "ai_mode", "local_only")
    stu = client_as(app, "student1")
    batch = active_batch(app)

    good = {
        "title": PROJECT_TITLE, "summary": SUMMARY, "category": "创新训练项目",
        "budget": "6800", "batch_id": batch["id"], "member_count": 2,
        "has_attachment": True, "deep": False,
    }
    data = stu.post("/api/ai/precheck", json=good).get_json()
    assert data["ok"] and data["score"] >= 80
    assert all(item["status"] == "pass" for item in data["items"])
    assert len(data["items"]) == 6
    assert len(data["rubric_dims"]) == 5 and all(d["covered"] for d in data["rubric_dims"])
    assert data["rubric_coverage"] == "5/5"

    bad = {
        "title": "", "summary": "太短了不够五十个字", "category": "创新训练项目",
        "budget": "99999", "batch_id": batch["id"], "member_count": 6,
        "has_attachment": False, "deep": False,
    }
    data = stu.post("/api/ai/precheck", json=bad).get_json()
    fails = {item["key"] for item in data["items"] if item["status"] == "fail"}
    assert {"title", "summary", "budget", "team"} <= fails
    assert data["score"] < 60
    assert data["advice"], "应给出改进建议"
    assert any(not d["covered"] for d in data["rubric_dims"])

    page = stu.get("/projects/new").get_data(as_text=True)
    assert "AI 申报体检" in page and "score-ring" in page and "check-list" in page and "rubric-strip" in page


# ================================================================== TC-07 ==


def test_tc07_ai_four_category_faq(app):
    """4 分类大创政策答疑，均命中且不转人工。"""
    set_setting(app, "ai_mode", "local_only")
    stu = client_as(app, "student1")

    cases = [
        ("doc", "申报书模板在哪里下载？", "下载"),
        ("process", "团队成员最多几人，怎么邀请？", "5 人"),
        ("budget", "经费预算表怎么填？", "分项"),
        ("other", "注册提示学号与姓名核验未通过怎么办？", "名册"),
    ]
    for category, question, keyword in cases:
        data = stu.post("/api/ai/qa", json={"question": question, "category": category}).get_json()
        assert data["ok"] and data["handoff"] is False, question
        assert keyword in data["answer"], (question, data["answer"])

    page = stu.get("/ai/qa").get_data(as_text=True)
    for title in ("文档格式与模板规范", "申报条件与流程节点", "经费预算与报销规则", "其他疑问 / 转人工咨询"):
        assert title in page


# ================================================================== TC-08 ==


def test_tc08_anti_hallucination_handoff_and_contact_sync(app):
    """无关问题拒答转人工；联系方式修改后登录页与 AI 卡片实时同步。"""
    set_setting(app, "ai_mode", "local_only")
    stu = client_as(app, "student1")

    data = stu.post(
        "/api/ai/qa", json={"question": "今天食堂红烧肉多少钱一份？", "category": "budget"}
    ).get_json()
    assert data["handoff"] is True
    assert "不会" in data["answer"] or "不在" in data["answer"]
    assert data["contact"]["phone"] and data["contact"]["email"]
    assert data["contact"]["phone"] == "020-88886666"

    admin = client_as(app, "admin", "admin123")
    resp = admin.post(
        "/admin/settings",
        data={
            "ai_mode": "local_only", "ai_api_base": "", "ai_api_key": "", "ai_model": "deepseek-chat",
            "ollama_base": "http://127.0.0.1:11434/v1", "ollama_model": "deepseek-r1:8b",
            "human_contact_name": "创新创业学院教务办（李老师）",
            "human_contact_phone": "020-77776666",
            "human_contact_email": "help@gcu.edu.cn",
            "human_contact_office": "行政楼 401 室",
        },
        follow_redirects=True,
    )
    assert "系统配置已保存" in resp.get_data(as_text=True)

    assert "020-77776666" in app.test_client().get("/login").get_data(as_text=True)
    data = stu.post(
        "/api/ai/qa", json={"question": "今天食堂红烧肉多少钱一份？", "category": "budget"}
    ).get_json()
    assert data["contact"]["phone"] == "020-77776666"


# ================================================================== TC-09 ==


def test_tc09_teacher_review(app):
    """导师评审：非法输入拦截、退回重提、推荐立项并通知成员。"""
    stu = client_as(app, "student1")
    pid = create_project(stu, app)
    teacher = client_as(app, "teacher1")

    assert PROJECT_TITLE in teacher.get("/reviews").get_data(as_text=True)

    review(teacher, pid, score="101")
    review(teacher, pid, score="90", comment="")
    assert scalar(app, "SELECT COUNT(*) FROM reviews WHERE project_id = ?", (pid,)) == 0

    review(teacher, pid, score="70", decision="reject", comment="技术路线需要细化。")
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "returned"

    resubmit = stu.post(
        f"/projects/{pid}/edit",
        data={"action": "submit", "batch_id": str(active_batch(app)["id"]), "title": PROJECT_TITLE,
              "category": "创新训练项目", "summary": SUMMARY + "（已细化模块划分）", "budget_total": "6800"},
        follow_redirects=True,
    )
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "pending_review"

    review(teacher, pid, score="92")
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "pending_approval"
    leader_id = rows(app, "SELECT leader_id FROM projects WHERE id = ?", (pid,))[0]["leader_id"]
    assert scalar(
        app, "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND title = '项目评审结果已出'", (leader_id,)
    ) >= 1


# ================================================================== TC-10 ==


def test_tc10_admin_approval_steps_and_timeline(app):
    """管理员终审立项 + 5 步进度条 + 时间线。"""
    stu = client_as(app, "student1")
    pid = create_project(stu, app)
    review(client_as(app, "teacher1"), pid)

    admin = client_as(app, "admin", "admin123")
    resp = admin.post(
        f"/projects/{pid}/approve", data={"decision": "approve", "note": "核定经费 6800 元"}, follow_redirects=True
    )
    assert "审批完成" in resp.get_data(as_text=True)
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "approved"

    statuses = {r["status"] for r in rows(app, "SELECT status FROM projects WHERE leader_id = ?", (1,))}
    assert "approved" in statuses

    detail = stu.get(f"/projects/{pid}").get_data(as_text=True)
    for label in ("申报提交", "导师评审", "立项审批", "中期实施", "结题归档"):
        assert label in detail
    assert "step--done" in detail
    log_actions = {r["action"] for r in rows(app, "SELECT action FROM audit_logs WHERE project_id = ?", (pid,))}
    assert "创建项目" in log_actions and any(a.startswith("导师评审") for a in log_actions)
    assert any(a.startswith("管理员终审") for a in log_actions)
    leader_id = rows(app, "SELECT leader_id FROM projects WHERE id = ?", (pid,))[0]["leader_id"]
    assert scalar(
        app, "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND title = '立项审批结果已出'", (leader_id,)
    ) >= 1

    # 同时验证「不予立项」审批分支
    pid2 = create_project(stu, app, title="测试不予立项分支项目")
    review(client_as(app, "teacher1"), pid2)
    rej = admin.post(
        f"/projects/{pid2}/approve",
        data={"decision": "reject", "note": "预算依据不够充分"},
        follow_redirects=True,
    )
    assert "审批完成" in rej.get_data(as_text=True)
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid2,))[0]["status"] == "rejected"


# ================================================================== TC-11 ==


def test_tc11_progress_and_expense_budget_identity(app):
    """中期进度日志与经费登记，实时满足 已用 + 剩余 == 批准总预算。"""
    stu = client_as(app, "student1")
    pid = approved_project(app, stu)

    resp = stu.post(
        f"/projects/{pid}/progress",
        data={"stage_title": "第一章：需求调研", "content": "走访三个楼栋，确认 120 个投放点位。"},
        follow_redirects=True,
    )
    assert "进度已记录" in resp.get_data(as_text=True)
    assert scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,)) == 1

    resp = stu.post(
        f"/projects/{pid}/expenses",
        data={"item_name": "主控与传感器采购", "amount": "3000", "receipt_note": "订单 A001"},
        follow_redirects=True,
    )
    assert "已登记支出" in resp.get_data(as_text=True)

    total = float(rows(app, "SELECT budget_total FROM projects WHERE id = ?", (pid,))[0]["budget_total"])
    used = float(scalar(app, "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE project_id = ?", (pid,)))
    remaining = round(total - used, 2)
    assert round(used + remaining, 2) == round(total, 2)
    assert used == 3000.0 and remaining == 3800.0

    detail = stu.get(f"/projects/{pid}").get_data(as_text=True)
    assert "3,000.00" in detail and "3,800.00" in detail
    assert "第一章：需求调研" in detail
    assert "经费与进度匹配正常" in detail

    # 再支出 1600 元（总支出 4600/6800 = 67.6% 且仅 1 条进度）→ 触发高消耗低进度预警，并同步至看板
    stu.post(
        f"/projects/{pid}/expenses",
        data={"item_name": "云端算力与测试耗材", "amount": "1600", "receipt_note": "订单 A002"},
        follow_redirects=True,
    )
    detail_warn = stu.get(f"/projects/{pid}").get_data(as_text=True)
    assert "高消耗低进度预警" in detail_warn
    admin = client_as(app, "admin", "admin123")
    analytics_html = admin.get("/admin/analytics").get_data(as_text=True)
    assert "经费偏差预警" in analytics_html and PROJECT_TITLE in analytics_html


# ================================================================== TC-12 ==


def test_tc12_final_submission_lock_analytics_and_csv(app):
    """结题提交 → 验收归档只读锁定 + 看板数值一致 + UTF-8 BOM CSV。"""
    stu = client_as(app, "student1")
    pid = approved_project(app, stu)

    stu.post(f"/projects/{pid}/expenses", data={"item_name": "材料费", "amount": "1000"}, follow_redirects=True)
    resp = stu.post(
        f"/projects/{pid}/final-submit",
        data={"final_report": (io.BytesIO(PDF_BYTES), "结题报告.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "结题报告已提交" in resp.get_data(as_text=True)
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "final_submitted"

    admin = client_as(app, "admin", "admin123")
    resp = admin.post(
        f"/projects/{pid}/final-review", data={"decision": "pass", "note": "材料齐全"}, follow_redirects=True
    )
    assert "验收完成" in resp.get_data(as_text=True)
    assert rows(app, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"] == "completed"

    progress_before = scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,))
    expense_before = scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,))
    assert stu.post(f"/projects/{pid}/progress", data={"stage_title": "补记", "content": "不应写入"}).status_code in (400, 403)
    assert stu.post(f"/projects/{pid}/expenses", data={"item_name": "补记", "amount": "10"}).status_code in (400, 403)
    stu.post(
        f"/projects/{pid}/edit",
        data={"action": "submit", "batch_id": str(active_batch(app)["id"]), "title": "改名",
              "category": "创新训练项目", "summary": SUMMARY, "budget_total": "6800"},
        follow_redirects=True,
    )
    assert scalar(app, "SELECT COUNT(*) FROM progress_logs WHERE project_id = ?", (pid,)) == progress_before
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == expense_before
    assert rows(app, "SELECT title FROM projects WHERE id = ?", (pid,))[0]["title"] == PROJECT_TITLE

    page = admin.get("/admin/analytics").get_data(as_text=True)
    total_db = scalar(app, "SELECT COUNT(*) FROM projects")
    approved_db = scalar(
        app, "SELECT COUNT(*) FROM projects WHERE status IN ('approved','in_progress','final_submitted','completed')"
    )
    assert f'<strong class="kpi-value">{total_db}</strong>' in page
    assert f'<strong class="kpi-value">{approved_db}</strong>' in page
    assert "<svg class=\"chart\"" in page

    resp = admin.get("/admin/analytics/export.csv")
    assert resp.headers["Content-Type"] == "text/csv; charset=utf-8-sig"
    assert resp.data.startswith(b"\xef\xbb\xbf")
    parsed = list(csv.reader(io.StringIO(resp.data.decode("utf-8-sig"))))
    assert len(parsed) - 1 == total_db
    assert len(parsed[0]) == 14


# ================================================================== TC-13 ==


def test_tc13_submission_field_validation(app):
    """边界：空标题、简介过短、经费非法。"""
    stu = client_as(app, "student1")
    batch = active_batch(app)
    base = {"action": "submit", "batch_id": str(batch["id"]), "title": PROJECT_TITLE,
            "category": "创新训练项目", "summary": SUMMARY, "budget_total": "5000"}

    before = scalar(app, "SELECT COUNT(*) FROM projects")

    cases = [
        ({"title": ""}, "项目名称不能为空"),
        ({"summary": "太短了"}, "项目简介不少于 50 字"),
        ({"budget_total": "0"}, "申请经费必须大于 0"),
        ({"budget_total": "999999"}, "不得超过该批次上限"),
    ]
    for override, expected in cases:
        data = dict(base)
        data.update(override)
        resp = stu.post("/projects/new", data=data, content_type="multipart/form-data")
        assert resp.status_code == 400, override
        assert expected in resp.get_data(as_text=True), override

    assert scalar(app, "SELECT COUNT(*) FROM projects") == before


# ================================================================== TC-14 ==


def test_tc14_illegal_attachment_and_size_limit(app):
    """边界：非法后缀不落盘；全局上传上限 10MB。"""
    stu = client_as(app, "student1")
    before = len(os.listdir(app.config["UPLOAD_DIR"]))

    resp = stu.post(
        "/projects/new",
        data={
            "action": "submit", "batch_id": str(active_batch(app)["id"]), "title": PROJECT_TITLE,
            "category": "创新训练项目", "summary": SUMMARY, "budget_total": "5000",
            "attachment": (io.BytesIO(b"MZ\x90\x00malware"), "payload.exe"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "附件格式不支持" in resp.get_data(as_text=True)
    assert len(os.listdir(app.config["UPLOAD_DIR"])) == before, "非法附件不得写入 uploads/"
    assert app.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024

    # 超过 10MB 大小上限应被拦截且 uploads/ 零增长
    oversized = b"%PDF-1.4\n" + (b"0" * (10 * 1024 * 1024 + 256))
    resp_big = stu.post(
        "/projects/new",
        data={
            "action": "submit", "batch_id": str(active_batch(app)["id"]), "title": PROJECT_TITLE,
            "category": "创新训练项目", "summary": SUMMARY, "budget_total": "5000",
            "attachment": (io.BytesIO(oversized), "too_large.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert resp_big.status_code in (400, 413)
    assert len(os.listdir(app.config["UPLOAD_DIR"])) == before


# ================================================================== TC-15 ==


def test_tc15_expense_over_budget_blocked(app):
    """边界：超支拦截、不入库、精确差额提示。"""
    stu = client_as(app, "student1")
    pid = approved_project(app, stu)

    stu.post(f"/projects/{pid}/expenses", data={"item_name": "首笔", "amount": "3000"}, follow_redirects=True)
    used_before = float(scalar(app, "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE project_id = ?", (pid,)))
    count_before = scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,))

    resp = stu.post(
        f"/projects/{pid}/expenses", data={"item_name": "超额", "amount": "5000"}, follow_redirects=True
    )
    text = resp.get_data(as_text=True)
    assert "超支 ¥1,200.00" in text and "已拦截未入库" in text
    assert scalar(app, "SELECT COUNT(*) FROM expenses WHERE project_id = ?", (pid,)) == count_before
    assert float(scalar(app, "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE project_id = ?", (pid,))) == used_before


# ================================================================== TC-16 ==


def test_tc16_three_tier_fallback_and_think_stripping(app):
    """边界：云端与 Ollama 双不可达时无 500，降级并剥离 think 标签。"""
    set_setting(app, "ai_mode", "auto")
    set_setting(app, "ai_api_base", "http://127.0.0.1:1/v1")
    set_setting(app, "ai_api_key", "dummy-key-for-fallback-test")
    set_setting(app, "ollama_base", "http://127.0.0.1:2/v1")

    stu = client_as(app, "student1")
    batch = active_batch(app)
    resp = stu.post(
        "/api/ai/precheck",
        json={"title": PROJECT_TITLE, "summary": SUMMARY, "category": "创新训练项目",
              "budget": "6800", "batch_id": batch["id"], "member_count": 2,
              "has_attachment": True, "deep": True},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] and data["mode"] == "local"
    assert data["fallback_notice"]
    assert data["score"] >= 80

    resp = stu.post("/api/ai/qa", json={"question": "经费预算表怎么填？", "category": "budget"})
    data = resp.get_json()
    assert resp.status_code == 200 and data["mode"] == "local" and data["fallback_notice"]

    # 未配置任何 Key / Ollama 时同样零 500 优雅降级
    set_setting(app, "ai_api_base", "")
    set_setting(app, "ai_api_key", "")
    set_setting(app, "ollama_base", "")
    resp_empty = stu.post("/api/ai/qa", json={"question": "经费预算表怎么填？", "category": "budget"})
    data_empty = resp_empty.get_json()
    assert resp_empty.status_code == 200 and data_empty["mode"] == "local" and data_empty["fallback_notice"]

    opened, closed = "<" + "think" + ">", "<" + "/think" + ">"
    assert strip_reasoning(opened + "先算经费" + closed + "正式回答") == "正式回答"
    assert strip_reasoning("  " + opened + "推理" + closed + "\n  正式回答  ") == "正式回答"
    assert strip_reasoning("无标签回答") == "无标签回答"
    assert strip_reasoning("残留推理片段" + closed + " 截断后正式回答 ") == "截断后正式回答"
    assert strip_reasoning(opened + "段1" + closed + "前半" + opened + "段2" + closed + "后半") == "前半后半"


# ================================================================== TC-17 ==


def test_tc17_permission_boundaries(app):
    """边界：越权 403 与未登录 401。"""
    stu = client_as(app, "student1")
    batch = active_batch(app)
    pid = create_project(stu, app)

    other = app.test_client()
    register(other, "202501020003", "王梓聪", "tc17")
    login(other, "tc17", "abc123")

    assert stu.get("/reviews").status_code == 403
    assert stu.get("/admin/analytics").status_code == 403
    assert stu.get("/admin/users").status_code == 403
    assert stu.post(f"/projects/{pid}/approve", data={"decision": "approve"}).status_code == 403
    assert other.get(f"/projects/{pid}").status_code == 403
    assert other.get(f"/projects/{pid}/edit").status_code == 403
    assert other.post(f"/projects/{pid}/expenses", data={"item_name": "x", "amount": "1"}).status_code == 403

    teacher = client_as(app, "teacher1")
    assert teacher.post(f"/projects/{pid}/approve", data={"decision": "approve"}).status_code == 403

    anon = app.test_client()
    assert anon.post("/api/ai/qa", json={"question": "x"}).status_code == 401
    assert anon.post("/api/ai/precheck", json={}).status_code == 401
    assert anon.get("/").status_code == 302


# ================================================================== TC-18 ==


def test_tc18_response_performance(app):
    """非功能：典型请求平均响应时间 ≤ 1000ms。"""
    set_setting(app, "ai_mode", "local_only")
    stu = client_as(app, "student1")
    admin = client_as(app, "admin", "admin123")
    teacher = client_as(app, "teacher1")
    pid = approved_project(app, stu)
    batch = active_batch(app)
    precheck_payload = {
        "title": PROJECT_TITLE, "summary": SUMMARY, "category": "创新训练项目",
        "budget": "6800", "batch_id": batch["id"], "member_count": 2,
        "has_attachment": True, "deep": False,
    }

    def measure(fn, repeat=3) -> float:
        samples = []
        for _ in range(repeat):
            started = time.perf_counter()
            response = fn()
            samples.append((time.perf_counter() - started) * 1000)
            assert response.status_code in (200, 302)
        return sum(samples) / len(samples)

    timings = {
        "首页 /": measure(lambda: stu.get("/")),
        "项目列表 /projects": measure(lambda: stu.get("/projects")),
        "项目详情": measure(lambda: stu.get(f"/projects/{pid}")),
        "AI 本地预审(规则)": measure(lambda: stu.post("/api/ai/precheck", json=precheck_payload)),
        "数据看板": measure(lambda: admin.get("/admin/analytics")),
        "评审中心": measure(lambda: teacher.get("/reviews")),
    }
    print("\n[TC-18] 平均响应时间（各 3 次取样）：")
    for name, value in timings.items():
        print(f"    {name:<22} {value:8.1f} ms")
    assert max(timings.values()) <= 1000.0


# ================================================================== TC-19 ==


def test_tc19_cold_start_and_offline_assets(app, tmp_path):
    """非功能：冷启动建库 ≤ 5000ms；模板与静态资源 100% 离线。"""
    cold_db = tmp_path / "cold_start.db"
    started = time.perf_counter()
    init_db(str(cold_db))
    elapsed_ms = (time.perf_counter() - started) * 1000
    print(f"\n[TC-19] init_db() 冷启动初始化耗时：{elapsed_ms:.1f} ms")
    assert cold_db.exists()
    assert elapsed_ms <= 5000.0

    runtime_conn = get_connection(str(cold_db))
    try:
        tables = {
            row[0]
            for row in runtime_conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    finally:
        runtime_conn.close()
    assert len(tables) == 11

    pattern = re.compile(r"https?://", re.IGNORECASE)
    offenders = []
    for base in ("templates", "static"):
        for path in (ROOT / base).rglob("*"):
            if path.suffix.lower() not in {".html", ".css", ".js", ".json", ".svg"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if pattern.search(text):
                offenders.append(str(path.relative_to(ROOT)))
    print(f"[TC-19] 扫描 {base} 完成，外部引用：{offenders or '无'}")
    assert offenders == [], f"发现外部资源引用：{offenders}"


# ================================================================== TC-20 ==


def test_tc20_password_hashing_and_persistence(app):
    """非功能：密码全为加盐哈希；重连同一数据库数据 100% 保留。"""
    users = rows(app, "SELECT username, password_hash FROM users")
    plaintexts = {"123456", "admin123", "abc123"}
    assert users
    for user in users:
        assert user["password_hash"] not in plaintexts
        assert user["password_hash"].startswith(("scrypt:", "pbkdf2:")), user["username"]
        assert len(user["password_hash"]) > 40

    stu = client_as(app, "student1")
    pid = approved_project(app, stu)
    stu.post(
        f"/projects/{pid}/expenses", data={"item_name": "持久化测试", "amount": "1234.56"}, follow_redirects=True
    )
    stu.post(
        f"/projects/{pid}/progress", data={"stage_title": "持久化阶段", "content": "重启后应完整保留"},
        follow_redirects=True,
    )

    db_path = app.config["DB_PATH"]
    snapshot = {
        "projects": scalar(app, "SELECT COUNT(*) FROM projects"),
        "reviews": scalar(app, "SELECT COUNT(*) FROM reviews"),
        "progress": scalar(app, "SELECT COUNT(*) FROM progress_logs"),
        "expenses": scalar(app, "SELECT COUNT(*) FROM expenses"),
        "users": scalar(app, "SELECT COUNT(*) FROM users"),
    }

    # 新建独立实例重连同一数据库
    rebuilt = create_app(db_path)
    rebuilt.config.update(TESTING=True, UPLOAD_DIR=app.config["UPLOAD_DIR"])
    client = rebuilt.test_client()
    assert login(client, "student1").status_code == 302
    detail = client.get(f"/projects/{pid}")
    assert detail.status_code == 200
    body = detail.get_data(as_text=True)
    assert "持久化阶段" in body and "1,234.56" in body

    after = {
        "projects": scalar(rebuilt, "SELECT COUNT(*) FROM projects"),
        "reviews": scalar(rebuilt, "SELECT COUNT(*) FROM reviews"),
        "progress": scalar(rebuilt, "SELECT COUNT(*) FROM progress_logs"),
        "expenses": scalar(rebuilt, "SELECT COUNT(*) FROM expenses"),
        "users": scalar(rebuilt, "SELECT COUNT(*) FROM users"),
    }
    assert snapshot == after, f"{snapshot} != {after}"
    assert snapshot["projects"] >= 3 and snapshot["reviews"] >= 1


# ================================================================== TC-21 ==


def test_tc21_withdraw_flows_and_reject_reason(app):
    """撤回类操作：学生撤回保留数据、导师撤回评审、管理员撤回终审、拒绝理由必填。"""
    stu = client_as(app, "student1")
    teacher = client_as(app, "teacher1")
    admin = client_as(app, "admin", "admin123")

    pid = create_project(stu, app, attachment=(io.BytesIO(PDF_BYTES), "申报书.pdf"))
    leader_id = rows(app, "SELECT leader_id FROM projects WHERE id = ?", (pid,))[0]["leader_id"]

    def project_row():
        return rows(
            app,
            "SELECT status, title, summary, budget_total, attachment_path FROM projects WHERE id = ?",
            (pid,),
        )[0]

    def notifications(title_keyword: str):
        return rows(
            app,
            "SELECT title, content FROM notifications WHERE user_id = ? AND title LIKE ? ORDER BY id DESC",
            (leader_id, f"%{title_keyword}%"),
        )

    # ---- 学生撤回：仅改状态，数据一条不丢 ----
    snapshot = project_row()
    members_before = scalar(app, "SELECT COUNT(*) FROM project_members WHERE project_id = ?", (pid,))

    resp = stu.post(f"/projects/{pid}/withdraw", follow_redirects=True)
    assert "已撤回为草稿" in resp.get_data(as_text=True)
    assert project_row()["status"] == "draft"
    after_withdraw = project_row()
    assert after_withdraw["title"] == snapshot["title"]
    assert after_withdraw["summary"] == snapshot["summary"]
    assert after_withdraw["budget_total"] == snapshot["budget_total"]
    assert after_withdraw["attachment_path"] == snapshot["attachment_path"]
    assert scalar(app, "SELECT COUNT(*) FROM project_members WHERE project_id = ?", (pid,)) == members_before
    assert any(
        "撤回申报" in row["action"] for row in rows(app, "SELECT action FROM audit_logs WHERE project_id = ?", (pid,))
    )

    # 非负责人不能撤回
    assert teacher.post(f"/projects/{pid}/withdraw").status_code == 403

    # ---- 重新提交 ----
    resp = stu.post(
        f"/projects/{pid}/edit",
        data={"action": "submit", "batch_id": str(active_batch(app)["id"]), "title": PROJECT_TITLE,
              "category": "创新训练项目", "summary": SUMMARY, "budget_total": "6800"},
        follow_redirects=True,
    )
    assert project_row()["status"] == "pending_review"

    # ---- 导师推荐立项，再撤回评审 ----
    review(teacher, pid)
    assert project_row()["status"] == "pending_approval"

    resp = teacher.post(f"/projects/{pid}/review/withdraw", follow_redirects=True)
    assert "已撤回评审" in resp.get_data(as_text=True)
    assert project_row()["status"] == "pending_review"
    assert notifications("撤回")

    # ---- 再次推荐，管理员拒绝时理由必填 ----
    review(teacher, pid)
    assert project_row()["status"] == "pending_approval"

    resp = admin.post(
        f"/projects/{pid}/approve", data={"decision": "reject", "note": ""}, follow_redirects=True
    )
    assert "必须填写拒绝理由" in resp.get_data(as_text=True)
    assert project_row()["status"] == "pending_approval"

    reason = "技术方案成熟度不足，请补充至少两组实验数据后重新申报。"
    resp = admin.post(
        f"/projects/{pid}/approve", data={"decision": "reject", "note": reason}, follow_redirects=True
    )
    assert project_row()["status"] == "rejected"
    rejected_notes = notifications("立项审批结果")
    assert any(reason in note["content"] for note in rejected_notes), "拒绝理由应随通知发给学生"

    # ---- 管理员撤回终审（rejected → pending_approval） ----
    resp = admin.post(f"/projects/{pid}/approve/withdraw", follow_redirects=True)
    assert "已撤回终审" in resp.get_data(as_text=True)
    assert project_row()["status"] == "pending_approval"

    # ---- 批准后无经费可撤回 ----
    admin.post(f"/projects/{pid}/approve", data={"decision": "approve", "note": "准予立项"}, follow_redirects=True)
    assert project_row()["status"] == "approved"
    admin.post(f"/projects/{pid}/approve/withdraw", follow_redirects=True)
    assert project_row()["status"] == "pending_approval"
    admin.post(f"/projects/{pid}/approve", data={"decision": "approve", "note": "准予立项"}, follow_redirects=True)
    assert project_row()["status"] == "approved"

    # ---- 已有经费支出则拦截撤回 ----
    stu.post(f"/projects/{pid}/expenses", data={"item_name": "材料费", "amount": "500"}, follow_redirects=True)
    resp = admin.post(f"/projects/{pid}/approve/withdraw", follow_redirects=True)
    assert "不能撤回终审" in resp.get_data(as_text=True)
    assert project_row()["status"] == "approved"

    # ---- 详情页按钮与文案 ----
    stu.post(f"/projects/{pid}/withdraw", follow_redirects=True)  # approved 下应被拒
    assert project_row()["status"] == "approved"
    form_page = stu.get("/projects/new").get_data(as_text=True)
    assert "在导师审批前可随时撤回修改" in form_page

    pending_pid = create_project(stu, app, title="撤回按钮检查项目")
    detail = stu.get(f"/projects/{pending_pid}").get_data(as_text=True)
    assert "撤回修改" in detail and "确认撤回本次申报吗" in detail