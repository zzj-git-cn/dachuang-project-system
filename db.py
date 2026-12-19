"""大学生创新创业项目管理系统 —— SQLite 数据层。

本模块只负责"数据底座"这一件事，不依赖 Flask：

    1. 解析数据库路径：支持 DACHUANG_DB_PATH 环境变量覆盖，默认 data/dachuang.db；
    2. 建表 + 关键索引（共 11 张表）；
    3. 空库时自动灌入演示种子数据，保证项目一跑起来就有可登录、可浏览的样例。

自检 / 初始化：
    python db.py
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import time
from datetime import datetime

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH_ENV = "DACHUANG_DB_PATH"
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "dachuang.db")

# 建表顺序即依赖顺序，打印行数时也沿用这个顺序
TABLES = (
    "student_roster",
    "users",
    "batches",
    "projects",
    "project_members",
    "reviews",
    "progress_logs",
    "expenses",
    "notifications",
    "audit_logs",
    "system_settings",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS student_roster (
    student_id TEXT PRIMARY KEY,
    real_name  TEXT NOT NULL,
    college    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    username             TEXT UNIQUE NOT NULL,
    password_hash        TEXT NOT NULL,
    role                 TEXT NOT NULL,
    student_id           TEXT UNIQUE REFERENCES student_roster(student_id),
    real_name            TEXT NOT NULL,
    college              TEXT DEFAULT '计算机工程学院',
    must_change_password INTEGER DEFAULT 0,
    created_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date   TEXT NOT NULL,
    max_budget REAL NOT NULL,
    is_active  INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id           INTEGER NOT NULL REFERENCES batches(id),
    leader_id          INTEGER NOT NULL REFERENCES users(id),
    title              TEXT NOT NULL,
    category           TEXT NOT NULL,
    summary            TEXT NOT NULL,
    budget_total       REAL NOT NULL,
    status             TEXT NOT NULL DEFAULT 'draft',
    attachment_name    TEXT,
    attachment_path    TEXT,
    final_report_name  TEXT,
    final_report_path  TEXT,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_members (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    student_id    TEXT NOT NULL,
    real_name     TEXT NOT NULL,
    member_role   TEXT DEFAULT '成员',
    invite_status TEXT DEFAULT 'accepted',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    reviewer_id INTEGER NOT NULL REFERENCES users(id),
    score       INTEGER NOT NULL,
    comment     TEXT NOT NULL,
    decision    TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS progress_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    author_id   INTEGER NOT NULL REFERENCES users(id),
    stage_title TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    item_name    TEXT NOT NULL,
    amount       REAL NOT NULL,
    receipt_note TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    is_read    INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    operator_id INTEGER NOT NULL REFERENCES users(id),
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_users_role            ON users(role);
CREATE INDEX IF NOT EXISTS idx_users_student_id      ON users(student_id);
CREATE INDEX IF NOT EXISTS idx_batches_active        ON batches(is_active);
CREATE INDEX IF NOT EXISTS idx_projects_batch        ON projects(batch_id);
CREATE INDEX IF NOT EXISTS idx_projects_leader       ON projects(leader_id);
CREATE INDEX IF NOT EXISTS idx_projects_status       ON projects(status);
CREATE INDEX IF NOT EXISTS idx_members_project       ON project_members(project_id);
CREATE INDEX IF NOT EXISTS idx_members_student       ON project_members(student_id);
CREATE INDEX IF NOT EXISTS idx_reviews_project       ON reviews(project_id);
CREATE INDEX IF NOT EXISTS idx_reviews_reviewer      ON reviews(reviewer_id);
CREATE INDEX IF NOT EXISTS idx_progress_project      ON progress_logs(project_id);
CREATE INDEX IF NOT EXISTS idx_expenses_project      ON expenses(project_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user    ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_audit_project         ON audit_logs(project_id);
"""

# ---------------------------------------------------------------- 种子数据 --

BATCH_NAME = "2026年大学生创新创业训练计划"

STUDENT_ROSTER = [
    ("202501020001", "郑梓健", "计算机工程学院"),
    ("202501020002", "骆明皓", "计算机工程学院"),
    ("202501020003", "王梓聪", "计算机工程学院"),
    ("202501020004", "蔡坤", "计算机工程学院"),
    ("202501020005", "肖锴峰", "计算机工程学院"),
    ("202501020006", "樊剑松", "计算机工程学院"),
    ("202501020007", "陆明轩", "电子信息工程学院"),
    ("202501020008", "沈知微", "管理学院"),
    ("202501020009", "顾承泽", "机械工程学院"),
    ("202501020010", "许清禾", "经济学院"),
    ("202510098917", "灭建国", "计算机工程学院"),
]

# (username, 明文密码, role, student_id, real_name, college, must_change_password)
DEMO_USERS = [
    ("student1", "123456", "student", "202501020001", "郑梓健", "计算机工程学院", 0),
    ("student2", "123456", "student", "202501020002", "骆明皓", "计算机工程学院", 0),
    ("teacher1", "123456", "teacher", None, "韩聪", "计算机工程学院", 0),
    ("admin", "admin123", "admin", None, "创新创业学院管理员", "创新创业学院", 0),
]

DEFAULT_SETTINGS = [
    ("ai_mode", "auto"),
    ("ai_api_base", ""),
    ("ai_api_key", ""),
    ("ai_model", "deepseek-chat"),
    ("ollama_base", "http://127.0.0.1:11434/v1"),
    ("ollama_model", ""),  # 由 detect_ollama_model() 填充
    ("human_contact_name", "创新创业学院教务办（王老师）"),
    ("human_contact_phone", "020-88886666"),
    ("human_contact_email", "dachuang@gcu.edu.cn"),
    ("human_contact_office", "行政楼 305 室（工作日 9:00-17:00）"),
]

AI_MODE_FALLBACK_MODEL = "deepseek-r1:7b"
_ollama_model_cache: str | None = None

DEFAULT_UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")

DEMO_PDF_SPECS = (
    (
        "demo_apply_pending.pdf",
        [
            "GCU Innovation & Entrepreneurship Project Proposal (Demo)",
            "Project: Campus Second-Hand Book Circulation Platform (LLM)",
            "Leader: 202501020001 | Category: Innovation Training | Budget: 4500 CNY",
            "Status: Pending Review | Generated automatically by db.init_db().",
        ],
    ),
    (
        "demo_apply_approved.pdf",
        [
            "GCU Innovation & Entrepreneurship Project Proposal (Demo)",
            "Project: Smart Greenhouse Monitoring & Early Warning System",
            "Leader: 202501020002 | Category: Innovation Training | Budget: 6400 CNY",
            "Status: Approved | Generated automatically by db.init_db().",
        ],
    ),
)


def _build_demo_pdf(lines: list[str]) -> bytes:
    """生成规范的单页 PDF 1.4 演示申报书附件（零外部依赖，浏览器与 PDF 阅读器均可直接打开）。"""
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    ops = ["BT", "/F1 13 Tf", "54 760 Td", "20 TL"]
    for idx, line in enumerate(lines):
        ops.append(f"({esc(line)}) Tj" if idx == 0 else f"T* ({esc(line)}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(out)


def ensure_demo_uploads(upload_dir: str | None = None) -> None:
    """幂等补齐种子项目引用的示例 PDF 附件，防止冷启动或演示点击下载报文件缺失。"""
    target_dir = upload_dir or DEFAULT_UPLOAD_DIR
    os.makedirs(target_dir, exist_ok=True)
    for filename, lines in DEMO_PDF_SPECS:
        fp = os.path.join(target_dir, filename)
        if not os.path.exists(fp):
            with open(fp, "wb") as fh:
                fh.write(_build_demo_pdf(lines))


def detect_ollama_model() -> str:
    """探测本机已安装的 deepseek/qwen 模型，取第一个；失败则回落默认值。"""
    global _ollama_model_cache
    if _ollama_model_cache is not None:
        return _ollama_model_cache

    try:
        result = subprocess.run(
            ["ollama", "list"],
            capture_output=True,
            text=True,
            timeout=3,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode == 0:
            for line in (result.stdout or "").splitlines()[1:]:
                name = line.split()[0].strip() if line.strip() else ""
                if name and ("deepseek" in name.lower() or "qwen" in name.lower()):
                    _ollama_model_cache = name
                    return name
    except Exception:  # 未安装 / 未启动 / 超时，一律静默降级
        pass

    _ollama_model_cache = AI_MODE_FALLBACK_MODEL
    return _ollama_model_cache


def default_settings() -> list[tuple[str, str]]:
    """当前版本的默认配置项（含动态探测的 ollama_model）。"""
    return [
        (key, detect_ollama_model() if key == "ollama_model" else value)
        for key, value in DEFAULT_SETTINGS
    ]


def _now() -> str:
    """统一的文本时间戳格式，便于直接展示与排序。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ 连接层 --


def resolve_db_path(db_path: str | None = None) -> str:
    """确定数据库绝对路径：显式参数 > 环境变量 > 项目默认值。"""
    raw = db_path or os.environ.get(DB_PATH_ENV) or DEFAULT_DB_PATH
    return os.path.abspath(os.path.expanduser(raw))


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """打开连接：自动建目录、启用外键约束、按列名取数。"""
    path = resolve_db_path(db_path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# -------------------------------------------------------------------- 建库 --


def init_db(db_path: str | None = None) -> str:
    """建表、建索引，空库时写入演示种子数据。返回实际使用的数据库路径。"""
    path = resolve_db_path(db_path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        conn.executescript(INDEX_SQL)

        if _is_empty(conn):
            _seed(conn)

        # 幂等补全默认配置：老库升级时只新增缺失键，绝不覆盖管理员已改的值
        _ensure_settings(conn)

        conn.commit()
    finally:
        conn.close()

    # 仅在初始化默认演示库时自动补齐种子附件，避免测试临时库写入项目 uploads/
    if db_path is None and not os.environ.get(DB_PATH_ENV):
        ensure_demo_uploads()

    return path


def _is_empty(conn: sqlite3.Connection) -> bool:
    """只要 users 表没有数据，就认为是全新库，需要灌种子。"""
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def _ensure_settings(conn: sqlite3.Connection) -> None:
    """补全缺失的 system_settings 默认项（幂等，不覆盖已有值）。"""
    conn.executemany(
        "INSERT OR IGNORE INTO system_settings (key, value) VALUES (?, ?)",
        default_settings(),
    )


def _seed(conn: sqlite3.Connection) -> None:
    """写入一整套可以直接演示的数据。"""
    conn.executemany(
        "INSERT OR IGNORE INTO student_roster (student_id, real_name, college) VALUES (?, ?, ?)",
        STUDENT_ROSTER,
    )

    # 密码一律加盐哈希存储，绝不落明文
    conn.executemany(
        """
        INSERT OR IGNORE INTO users
            (username, password_hash, role, student_id, real_name, college,
             must_change_password, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                username,
                generate_password_hash(raw_password),
                role,
                student_id,
                real_name,
                college,
                must_change,
                "2026-03-01 09:00:00",
            )
            for username, raw_password, role, student_id, real_name, college, must_change in DEMO_USERS
        ],
    )

    conn.execute(
        """
        INSERT INTO batches (name, start_date, end_date, max_budget, is_active, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (BATCH_NAME, "2026-03-01", "2026-12-31", 10000.0, 1, "2026-03-01 08:30:00"),
    )

    user_id = {
        row["username"]: row["id"]
        for row in conn.execute("SELECT id, username FROM users").fetchall()
    }
    batch_id = conn.execute(
        "SELECT id FROM batches WHERE name = ?", (BATCH_NAME,)
    ).fetchone()["id"]

    # ---- 项目 1：待评审 ----
    project_review_id = conn.execute(
        """
        INSERT INTO projects
            (batch_id, leader_id, title, category, summary, budget_total, status,
             attachment_name, attachment_path, final_report_name, final_report_path,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            user_id["student1"],
            "基于大模型的校园二手书循环交易平台",
            "创业训练项目",
            "面向校内二手教材流转场景，结合大模型自动生成书况描述与合理定价建议，"
            "提供以班级为单位的预约撮合、信用评价与线下自提点管理能力，"
            "目标是降低每学期教材支出并减少纸张浪费。",
            8000.0,
            "pending_review",
            "立项申报书.pdf",
            "uploads/demo_apply_pending.pdf",
            None,
            None,
            "2026-03-08 10:12:00",
            "2026-03-08 10:12:00",
        ),
    ).lastrowid

    # ---- 项目 2：已立项，带进度日志与经费支出 ----
    project_approved_id = conn.execute(
        """
        INSERT INTO projects
            (batch_id, leader_id, title, category, summary, budget_total, status,
             attachment_name, attachment_path, final_report_name, final_report_path,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            user_id["student2"],
            "智慧农业大棚环境监测与预警系统",
            "创新训练项目",
            "以低功耗传感器节点采集温湿度、光照与土壤含水率，边缘端完成异常判定，"
            "通过网关上传至管理端，为小规模种植户提供阈值预警与历史曲线回溯，"
            "重点解决人工巡棚不及时导致的减产问题。",
            6400.0,
            "approved",
            "立项申报书.pdf",
            "uploads/demo_apply_approved.pdf",
            None,
            None,
            "2026-03-09 14:05:00",
            "2026-03-20 09:40:00",
        ),
    ).lastrowid

    conn.executemany(
        """
        INSERT INTO project_members
            (project_id, user_id, student_id, real_name, member_role, invite_status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (project_review_id, user_id["student1"], "202501020001", "郑梓健", "负责人", "accepted", "2026-03-08 10:12:00"),
            (project_review_id, user_id["student2"], "202501020002", "骆明皓", "成员", "accepted", "2026-03-08 10:15:00"),
            (project_review_id, None, "202501020007", "陆明轩", "成员", "pending", "2026-03-08 10:16:00"),
            (project_approved_id, user_id["student2"], "202501020002", "骆明皓", "负责人", "accepted", "2026-03-09 14:05:00"),
            (project_approved_id, None, "202501020003", "王梓聪", "成员", "accepted", "2026-03-09 14:20:00"),
            (project_approved_id, None, "202501020004", "蔡坤", "成员", "accepted", "2026-03-09 14:22:00"),
        ],
    )

    # 已立项项目的评审记录（待评审项目保持无评审，便于演示"待办"）
    conn.execute(
        """
        INSERT INTO reviews (project_id, reviewer_id, score, comment, decision, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            project_approved_id,
            user_id["teacher1"],
            88,
            "选题贴近实际生产需求，硬件选型与预算合理，建议细化传感器节点的功耗测试方案。",
            "approved",
            "2026-03-18 16:30:00",
        ),
    )

    conn.execute(
        """
        INSERT INTO progress_logs (project_id, author_id, stage_title, content, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            project_approved_id,
            user_id["student2"],
            "第一章：需求调研与节点选型",
            "完成 3 个大棚的实地走访，确认监测点位与供电条件；横向对比 DHT22、SHT30 与土壤电容式传感器，"
            "初步确定主控采用 ESP32-C3，整节点待机电流实测约 12μA。",
            "2026-04-10 20:15:00",
        ),
    )

    conn.execute(
        """
        INSERT INTO expenses (project_id, item_name, amount, receipt_note, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            project_approved_id,
            "传感器与主控模块采购",
            1280.50,
            "淘宝订单 202604150001，含 ESP32-C3 开发板 4 块、SHT30 温湿度模块 6 个、电容式土壤湿度探头 4 个",
            "2026-04-15 11:00:00",
        ),
    )

    conn.executemany(
        """
        INSERT INTO audit_logs (project_id, operator_id, action, detail, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (project_review_id, user_id["student1"], "提交立项申请", "项目创建并提交至待评审状态，附件：立项申报书.pdf", "2026-03-08 10:12:00"),
            (project_approved_id, user_id["student2"], "提交立项申请", "项目创建并提交至待评审状态，附件：立项申报书.pdf", "2026-03-09 14:05:00"),
            (project_approved_id, user_id["teacher1"], "评审通过", "评分 88 分，意见：选题贴近实际，预算合理，同意立项。", "2026-03-18 16:30:00"),
        ],
    )


# -------------------------------------------------------------------- 自检 --


def main() -> None:
    started = time.perf_counter()
    path = init_db()
    elapsed_ms = (time.perf_counter() - started) * 1000

    print("大学生创新创业项目管理系统 · 数据层初始化")
    print(f"数据库路径: {path}")
    print(f"环境变量覆盖: {DB_PATH_ENV}={os.environ.get(DB_PATH_ENV) or '(未设置，使用默认路径)'}")
    print("-" * 48)
    print(f"{'表名':<20}{'行数':>8}")
    print("-" * 48)

    with get_connection(path) as conn:
        total = 0
        for table in TABLES:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            total += count
            print(f"{table:<20}{count:>8}")
        index_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'index' AND name LIKE 'idx_%'"
        ).fetchone()[0]

    print("-" * 48)
    print(f"{'合计':<20}{total:>8}")
    print(f"自定义索引数量: {index_count}")
    print(f"初始化耗时: {elapsed_ms:.1f} ms")


if __name__ == "__main__":
    main()