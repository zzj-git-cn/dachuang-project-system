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
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime

from werkzeug.security import generate_password_hash

from demo_pdf import (
    PRESET_FILENAMES,
    build_demo_pdf,
    is_legacy_generated_demo_pdf,
    is_new_preset_pdf,
)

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

# 两份演示种子项目的唯一数据源：_seed() 写入数据库，演示 PDF 也从同一份数据取值。
SEED_PROJECTS = (
    {
        "username": "student1",
        "title": "基于大模型的校园二手书循环交易平台",
        "category": "创业训练项目",
        "summary": (
            "面向校内二手教材流转场景，结合大模型自动生成书况描述与合理定价建议，"
            "提供以班级为单位的预约撮合、信用评价与线下自提点管理能力，"
            "目标是降低每学期教材支出并减少纸张浪费。"
        ),
        "budget_total": 8000.0,
        "status": "pending_review",
        "attachment_name": "立项申报书.pdf",
        "attachment_path": "uploads/demo_apply_pending.pdf",
        "created_at": "2026-03-08 10:12:00",
        "updated_at": "2026-03-08 10:12:00",
    },
    {
        "username": "student2",
        "title": "智慧农业大棚环境监测与预警系统",
        "category": "创新训练项目",
        "summary": (
            "以低功耗传感器节点采集温湿度、光照与土壤含水率，边缘端完成异常判定，"
            "通过网关上传至管理端，为小规模种植户提供阈值预警与历史曲线回溯，"
            "重点解决人工巡棚不及时导致的减产问题。"
        ),
        "budget_total": 6400.0,
        "status": "approved",
        "attachment_name": "立项申报书.pdf",
        "attachment_path": "uploads/demo_apply_approved.pdf",
        "created_at": "2026-03-09 14:05:00",
        "updated_at": "2026-03-20 09:40:00",
    },
)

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

def _open_readonly_db(path: str) -> sqlite3.Connection:
    """以只读 URI 打开 SQLite，只用于核对演示种子项目记录，不写数据库。"""
    posix = path.replace("\\", "/")
    uri = "file:" + urllib.parse.quote(posix, safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_demo_project_rows(conn: sqlite3.Connection) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for spec in SEED_PROJECTS:
        row = conn.execute(
            """
            SELECT p.id, p.title, p.category, p.summary, p.budget_total, p.status,
                   p.attachment_name, p.attachment_path,
                   u.username AS leader_username, b.name AS batch_name
            FROM projects p
            JOIN users u ON u.id = p.leader_id
            JOIN batches b ON b.id = p.batch_id
            WHERE p.attachment_path = ?
            ORDER BY p.id
            LIMIT 1
            """,
            (spec["attachment_path"],),
        ).fetchone()
        if row is not None:
            rows[spec["attachment_path"]] = dict(row)
    return rows


def _is_seed_project_row(row: dict, spec: dict) -> bool:
    """数据库记录是否仍与原始演示种子项目完全一致（用于缺失文件的生成判定）。"""
    try:
        budget_match = abs(float(row.get("budget_total") or 0) - float(spec["budget_total"])) < 0.005
    except (TypeError, ValueError):
        budget_match = False
    return (
        row.get("leader_username") == spec["username"]
        and row.get("title") == spec["title"]
        and row.get("category") == spec["category"]
        and row.get("summary") == spec["summary"]
        and budget_match
        and row.get("status") == spec["status"]
        and row.get("attachment_name") == spec["attachment_name"]
        and row.get("attachment_path") == spec["attachment_path"]
    )


def _atomic_write_bytes(path: str, data: bytes) -> None:
    """同目录临时文件 + fsync + os.replace，失败时清理临时文件且不破坏原文件。"""
    absolute = os.path.abspath(path)
    directory = os.path.dirname(absolute) or "."
    fd, tmp_path = tempfile.mkstemp(
        prefix="." + os.path.basename(absolute) + ".", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, absolute)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _create_legacy_backup(target_path: str, old_data: bytes) -> str:
    """覆盖旧预置 PDF 前保留可回溯备份；已有同内容备份时直接复用。"""
    base = target_path + ".bak"
    for idx in range(100):
        candidate = base if idx == 0 else f"{base}.{idx}"
        if os.path.exists(candidate):
            try:
                with open(candidate, "rb") as fh:
                    if fh.read() == old_data:
                        return candidate
            except OSError:
                pass
            continue
        _atomic_write_bytes(candidate, old_data)
        return candidate
    raise RuntimeError("旧预置 PDF 备份数量过多，已停止升级")


def ensure_demo_uploads(
    upload_dir: str | os.PathLike | None = None, db_path: str | None = None
) -> dict:
    """幂等生成/升级两份预置演示 PDF，并返回处理报告。

    - 文件不存在：仅当数据库对应记录仍是原始演示种子项目时生成；
    - 文件已是当前版本：保持不变；
    - 文件明确匹配旧版自动生成预置 PDF 且数据库存在对应项目：先备份再原子升级；
    - 其它任何文件（用户上传/替换/无法确认）：一律跳过并报告，绝不覆盖。
    """
    target_dir = os.fspath(upload_dir) if upload_dir is not None else DEFAULT_UPLOAD_DIR
    os.makedirs(target_dir, exist_ok=True)
    report: dict[str, list[dict]] = {
        "generated": [],
        "upgraded": [],
        "unchanged": [],
        "skipped": [],
        "failed": [],
    }

    resolved_db = resolve_db_path(db_path)
    rows: dict[str, dict] = {}
    db_error = ""
    try:
        conn = _open_readonly_db(resolved_db)
        try:
            rows = _load_demo_project_rows(conn)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        db_error = f"{type(exc).__name__}: {exc}"

    for spec in SEED_PROJECTS:
        attachment_path = spec["attachment_path"]
        filename = attachment_path.rsplit("/", 1)[-1]
        if filename not in PRESET_FILENAMES:
            continue
        target_path = os.path.join(target_dir, filename)
        row = rows.get(attachment_path)
        backup_path: str | None = None
        try:
            if os.path.exists(target_path):
                with open(target_path, "rb") as fh:
                    existing = fh.read()
            else:
                existing = None

            if existing is None:
                if row is None:
                    reason = "未找到对应演示项目数据库记录" + (f"（{db_error}）" if db_error else "")
                    report["skipped"].append({"filename": filename, "reason": reason})
                    print(f"[演示附件] 跳过 {filename}：{reason}，未生成", file=sys.stderr)
                    continue
                if not _is_seed_project_row(row, spec):
                    reason = "数据库对应项目已不是原始演示种子项目"
                    report["skipped"].append({"filename": filename, "reason": reason})
                    print(f"[演示附件] 跳过 {filename}：{reason}，未生成", file=sys.stderr)
                    continue
                data = build_demo_pdf(row)
                if not is_new_preset_pdf(data):
                    raise RuntimeError("生成的 PDF 未包含当前预置版本标记")
                _atomic_write_bytes(target_path, data)
                report["generated"].append({"filename": filename, "path": target_path})
                continue

            if is_new_preset_pdf(existing):
                report["unchanged"].append({"filename": filename})
                continue

            if is_legacy_generated_demo_pdf(filename, existing):
                if row is None:
                    reason = "旧预置 PDF 找不到对应数据库项目记录，无法确认"
                    report["skipped"].append({"filename": filename, "reason": reason})
                    print(f"[演示附件] 跳过 {filename}：{reason}，未覆盖", file=sys.stderr)
                    continue
                data = build_demo_pdf(row)
                if not is_new_preset_pdf(data):
                    raise RuntimeError("生成的 PDF 未包含当前预置版本标记")
                backup_path = _create_legacy_backup(target_path, existing)
                _atomic_write_bytes(target_path, data)
                report["upgraded"].append(
                    {"filename": filename, "path": target_path, "backup": backup_path}
                )
                print(
                    f"[演示附件] 已升级 {filename}（旧文件备份：{backup_path}）",
                    file=sys.stderr,
                )
                continue

            reason = "文件内容不是旧版预置 PDF，也不是当前预置版本，无法确认"
            report["skipped"].append({"filename": filename, "reason": reason})
            print(f"[演示附件] 跳过 {filename}：{reason}，保持原样", file=sys.stderr)
        except Exception as exc:
            entry = {
                "filename": filename,
                "error": f"{type(exc).__name__}: {exc}",
                "backup": backup_path,
            }
            report["failed"].append(entry)
            print(
                f"[演示附件] 处理失败 {filename}：{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )

    return report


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


def init_db(
    db_path: str | None = None, upload_dir: str | os.PathLike | None = None
) -> str:
    """建表、建索引，空库时写入演示种子数据。返回实际使用的数据库路径。

    upload_dir 显式传入时，初始化后会在这份目录生成两份中文演示 PDF；
    未传入时仅在默认演示库路径下自动处理项目 uploads/，避免临时库污染真实目录。
    """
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

    # 仅在初始化默认演示库或显式指定附件目录时自动处理种子附件，避免测试临时库写入项目 uploads/
    if upload_dir is not None:
        ensure_demo_uploads(upload_dir, db_path=path)
    elif db_path is None and not os.environ.get(DB_PATH_ENV):
        ensure_demo_uploads(db_path=path)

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

    # ---- 两份演示种子项目：统一从 SEED_PROJECTS 写入 ----
    project_ids: dict[str, int] = {}
    for spec in SEED_PROJECTS:
        project_ids[spec["attachment_path"]] = conn.execute(
            """
            INSERT INTO projects
                (batch_id, leader_id, title, category, summary, budget_total, status,
                 attachment_name, attachment_path, final_report_name, final_report_path,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                user_id[spec["username"]],
                spec["title"],
                spec["category"],
                spec["summary"],
                spec["budget_total"],
                spec["status"],
                spec["attachment_name"],
                spec["attachment_path"],
                None,
                None,
                spec["created_at"],
                spec["updated_at"],
            ),
        ).lastrowid
    project_review_id = project_ids["uploads/demo_apply_pending.pdf"]
    project_approved_id = project_ids["uploads/demo_apply_approved.pdf"]

    conn.executemany(
        """
        INSERT INTO project_members
            (project_id, user_id, student_id, real_name, member_role, invite_status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (project_review_id, user_id["student1"], "202501020001", "郑梓健", "负责人", "accepted", "2026-03-08 10:12:00"),
            (project_review_id, None, "202501020004", "蔡坤", "成员", "accepted", "2026-03-08 10:15:00"),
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
