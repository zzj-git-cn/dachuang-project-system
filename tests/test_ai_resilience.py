"""AI 答疑与申报深度建议的韧性测试。

全部使用临时库，不读写 data/dachuang.db，不改管理员真实配置。
模型不可用场景指向本机回环地址；模拟模型也只监听 127.0.0.1。
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_assistant  # noqa: E402
from app import create_app  # noqa: E402
from db import get_connection  # noqa: E402

SUMMARY = (
    "针对校园快递末端配送效率低、取件排队时间长的现状，本项目拟构建基于智能柜与预约调度算法的协同系统。"
    "研究内容包括柜格动态分配模型、错峰取件提醒机制与室内路径引导算法；技术路线为先做需求调研与数据采集，"
    "再完成原型开发与压力测试，最后在两栋宿舍楼开展为期八周的试点验证。"
    "预期成果为一套可运行的调度系统与一份试点效果分析报告，目标是将平均取件等待时间压缩到三分钟以内。"
)
PROJECT_TITLE = "校园快递末端配送协同调度系统"
QA_QUESTION = "经费预算表怎么填？"
REFUSE_QUESTION = "今天食堂红烧肉多少钱一份？"


@pytest.fixture()
def app(tmp_path):
    db_path = tmp_path / "ai_resilience.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    application = create_app(str(db_path))
    application.config.update(TESTING=True, UPLOAD_DIR=str(upload_dir))
    return application


def set_setting(app, key: str, value: str) -> None:
    conn = get_connection(app.config["DB_PATH"])
    try:
        conn.execute(
            "INSERT OR REPLACE INTO system_settings (key, value) VALUES (?, ?)",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def client_as(app, username: str = "student1", password: str = "123456"):
    client = app.test_client()
    assert client.post("/login", data={"username": username, "password": password}).status_code == 302
    return client


def active_batch_id(app) -> int:
    conn = get_connection(app.config["DB_PATH"])
    try:
        row = conn.execute("SELECT id FROM batches WHERE is_active = 1 ORDER BY id LIMIT 1").fetchone()
        return int(row["id"])
    finally:
        conn.close()


def deep_payload(app) -> dict:
    return {
        "title": PROJECT_TITLE,
        "summary": SUMMARY,
        "category": "创新训练项目",
        "budget": "6800",
        "batch_id": active_batch_id(app),
        "member_count": 2,
        "has_attachment": True,
        "deep": True,
    }


def timed_post(client, path: str, payload: dict):
    started = time.perf_counter()
    response = client.post(path, json=payload)
    elapsed = time.perf_counter() - started
    return response, elapsed, response.get_json()


class _SimulatedModelHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A003
        return

    def do_GET(self):  # noqa: N802
        body = b'{"models":[{"name":"sim-local"}]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if getattr(self.server, "delay", 0):
            time.sleep(self.server.delay)
        payload = {
            "choices": [
                {
                    "message": {
                        "content": getattr(self.server, "content", "模拟模型回答：预算按设备与材料费等科目分项填写，并写清测算依据。")
                    }
                }
            ]
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.fixture()
def model_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SimulatedModelHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def simulated_model(model_server):
    host, port = model_server.server_address
    return f"http://{host}:{port}/v1"


@pytest.fixture()
def hanging_model():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    stop = threading.Event()
    held: list[socket.socket] = []

    def _serve():
        sock.settimeout(0.3)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
                held.append(conn)
            except OSError:
                continue

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}/v1"
    finally:
        stop.set()
        for conn in held:
            try:
                conn.close()
            except OSError:
                pass
        sock.close()


def test_local_only_qa_and_deep_advice_skip_model(app, hanging_model):
    set_setting(app, "ai_mode", "local_only")
    set_setting(app, "ai_api_base", "")
    set_setting(app, "ai_api_key", "")
    set_setting(app, "ollama_base", hanging_model)
    stu = client_as(app)

    resp, elapsed, data = timed_post(
        stu, "/api/ai/qa", {"question": QA_QUESTION, "category": "budget"}
    )
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["handoff"] is False
    assert data["mode"] == "local"
    assert data["source"] == "内置知识库"
    assert "分项" in data["answer"]
    assert data["basis"]
    assert elapsed < 1.5

    resp, elapsed, data = timed_post(stu, "/api/ai/precheck", deep_payload(app))
    assert resp.status_code == 200 and data["ok"] is True
    assert data["mode"] == "local"
    assert data["mode_label"] == "内置表单规则"
    assert data["ai_advice"]
    assert "1." in data["ai_advice"]
    assert "未调用大模型" in (data["fallback_notice"] or "")
    assert elapsed < 1.5


def test_auto_falls_back_quickly_when_model_unavailable(app, hanging_model):
    set_setting(app, "ai_mode", "auto")
    set_setting(app, "ai_api_base", "")
    set_setting(app, "ai_api_key", "")
    set_setting(app, "ollama_base", hanging_model)
    stu = client_as(app)

    resp, elapsed, data = timed_post(
        stu, "/api/ai/qa", {"question": QA_QUESTION, "category": "budget"}
    )
    assert resp.status_code == 200 and data["ok"] is True
    assert data["mode"] == "local"
    assert data["source"] == "内置知识库"
    assert data["answer"]
    assert "分项" in data["answer"]
    assert data["fallback_notice"]
    assert "内置" in data["fallback_notice"]
    assert elapsed < 4.0

    resp, elapsed, data = timed_post(stu, "/api/ai/precheck", deep_payload(app))
    assert resp.status_code == 200 and data["ok"] is True
    assert data["mode"] == "local"
    assert data["ai_advice"], "模型不可用时申报深度建议仍应返回正文"
    assert data["mode_label"] == "内置表单规则"
    assert data["fallback_notice"]
    assert elapsed < 4.0


def test_auto_uses_simulated_local_model_and_labels_source(app, simulated_model):
    set_setting(app, "ai_mode", "auto")
    set_setting(app, "ai_api_base", "")
    set_setting(app, "ai_api_key", "")
    set_setting(app, "ollama_base", simulated_model)
    set_setting(app, "ollama_model", "sim-local")
    stu = client_as(app)

    resp, elapsed, data = timed_post(
        stu, "/api/ai/qa", {"question": QA_QUESTION, "category": "budget"}
    )
    assert resp.status_code == 200 and data["ok"] is True
    assert data["mode"] == "ollama"
    assert data["source"] == "本地大模型"
    assert "模拟模型回答" in data["answer"]
    assert data["basis"]
    assert elapsed < 3.0

    resp, _, data = timed_post(stu, "/api/ai/precheck", deep_payload(app))
    assert data["mode"] == "ollama"
    assert "模拟模型回答" in (data["ai_advice"] or "")
    assert data["source"] == "本地大模型"


def test_ollama_only_reports_model_unavailable_without_faking_success(app, hanging_model):
    set_setting(app, "ai_mode", "ollama_only")
    set_setting(app, "ai_api_base", "")
    set_setting(app, "ai_api_key", "")
    set_setting(app, "ollama_base", hanging_model)
    stu = client_as(app)

    _, elapsed, data = timed_post(
        stu, "/api/ai/qa", {"question": QA_QUESTION, "category": "budget"}
    )
    assert data["mode"] == "local"
    assert data["source"] == "内置知识库"
    assert data["model_unavailable"] is True
    assert "仅模型模式失败" in (data["fallback_notice"] or "")
    assert "本地模型不可用" in (data["fallback_notice"] or "")
    assert data["answer"]
    assert elapsed < 4.0

    _, _, refuse = timed_post(
        stu, "/api/ai/qa", {"question": REFUSE_QUESTION, "category": "budget"}
    )
    assert refuse["handoff"] is True
    assert not refuse.get("model_unavailable")
    assert "不在" in refuse["answer"]
    assert refuse["human_guide"]


def test_refusal_and_qa_page_show_basis_source_without_unverified_contacts(app):
    set_setting(app, "ai_mode", "local_only")
    stu = client_as(app)

    _, _, data = timed_post(
        stu, "/api/ai/qa", {"question": REFUSE_QUESTION, "category": "budget"}
    )
    assert data["handoff"] is True
    assert data["source"] == "内置知识库"
    assert "人工" in data["answer"] or "教务办" in data["answer"]

    page = stu.get("/ai/qa").get_data(as_text=True)
    assert "依据" in page and "来源" in page
    assert "技术分值与诊断" in page
    assert "人工咨询指引" in page
    assert "!data.handoff && data.fallback_notice" in page
    assert "020-88886666" not in page
    assert "dachuang@gcu.edu.cn" not in page
    assert "行政楼 305" not in page
    assert "无缝" not in page
    assert "获取大模型深度建议" not in page


def test_quick_precheck_source_is_consistent(app):
    stu = client_as(app)
    data = stu.post("/api/ai/precheck", json={**deep_payload(app), "deep": False}).get_json()
    assert data["source"] == data["mode_label"] == ai_assistant.LOCAL_RULE_LABEL
    assert not data["ai_advice"]
    assert "「获取申报建议」" in data["fallback_notice"]
    assert ">获取申报建议</button>" in stu.get("/projects/new").text


@pytest.mark.parametrize("mode", ["auto", "ollama_only"])
def test_generation_after_successful_probe(app, simulated_model, model_server, monkeypatch, mode):
    """缩短测试专用超时，覆盖探测成功后的空回复、无响应，以及恢复后的来源。"""
    for key, value in dict(ai_mode=mode, ai_api_base="", ai_api_key="", ollama_base=simulated_model,
                           ollama_model="sim-local").items():
        set_setting(app, key, value)
    stu = client_as(app)
    monkeypatch.setattr(ai_assistant, "OLLAMA_TIMEOUT", 0.3)
    for path, payload, field, source in [
        ("/api/ai/qa", {"question": QA_QUESTION, "category": "budget"}, "answer", "内置知识库"),
        ("/api/ai/precheck", deep_payload(app), "ai_advice", "内置表单规则"),
    ]:
        for text, delay, reason in [
            ("   ", 0, "未返回内容"),
            ("\u200b\ufeff", 0, "未返回内容"),
            ("延迟回复", 0.7, "未响应"),
        ]:
            model_server.content, model_server.delay = text, delay
            data = stu.post(path, json=payload).get_json()
            assert data["ok"] and data["mode"] == "local"
            assert data["source"] == data["mode_label"] == source
            assert data[field].strip() and data[field] != text
            if field == "answer":
                assert data["model_unavailable"] == (mode == "ollama_only")
            assert reason in data["fallback_notice"]
            assert ("仅模型模式失败" in data["fallback_notice"]) == (mode == "ollama_only")
        model_server.content, model_server.delay = "模拟恢复", 0
        data = stu.post(path, json=payload).get_json()
        assert data["mode"] == "ollama" and data[field] == "模拟恢复"
        assert not data.get("model_unavailable")
        assert data["source"] == "本地大模型" and not data["fallback_notice"]
