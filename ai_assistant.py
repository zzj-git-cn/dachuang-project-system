"""AI 助手模块。

三大能力：
    1. 三级优雅降级调用器：云端 OpenAI 兼容接口 → 本地 Ollama → 内置规则/知识库
    2. AI 申报格式智能预审（6 维确定性规则打底 + 大模型润色建议）
    3. 4 分类政策答疑：Okapi BM25 + 字符二元组混合检索、轻量 RAG 上下文锚定、
       置信度门控选择性拒答与人工窗口兜底

学术依据：
    * Robertson & Zaragoza (2009), Okapi BM25 概率相关性框架
    * Wen et al. (2025, TACL), 选择性拒答（Abstention）与未知边界识别
    * Li et al. (2025, Computers & Education: AI), 教育场景 RAG 事实锚定防幻觉

设计约束：
    * 仅使用 Python 标准库（urllib.request / math），零额外依赖；
    * 任何一级失败均不返回 500，自动降级至内置检索引擎；
    * 显式人工意图、大模型 [NEED_HUMAN] 或检索置信度低于阈值 τ 时一律转人工。
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import urllib.error
import urllib.request
from collections import Counter
from contextlib import contextmanager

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

from auth import login_required, role_required
from db import DEFAULT_SETTINGS, detect_ollama_model, get_connection

ai_bp = Blueprint("ai", __name__)

MODE_LABELS = {
    "cloud": "在线大模型",
    "ollama": "本地大模型",
    "local": "内置知识库",
}
LOCAL_RULE_LABEL = "内置表单规则"
AI_MODES = ("auto", "ollama_only", "local_only")
AI_MODE_TITLES = {
    "auto": "自动三级降级（云端 → 本地 Ollama → 内置规则）",
    "ollama_only": "仅使用本地 Ollama",
    "local_only": "仅使用内置规则 / 知识库",
}
NEED_HUMAN_MARK = "[NEED_HUMAN]"
CLOUD_TIMEOUT = 6.0
OLLAMA_TIMEOUT = 13.0
PROBE_TIMEOUT = 1.0
HUMAN_GUIDE = "如需进一步确认，请联系创新创业学院教务办或系统管理员。"

PRESETS = {
    "deepseek": {"base": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "dashscope": {"base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
}


# ---------------------------------------------------------------- 基础工具 --


@contextmanager
def _db():
    conn = get_connection(current_app.config["DB_PATH"])
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def load_settings() -> dict[str, str]:
    """读取 system_settings，并用当前版本默认值补齐缺失键。"""
    with _db() as conn:
        rows = conn.execute("SELECT key, value FROM system_settings").fetchall()
    data = {row["key"]: row["value"] for row in rows}
    for key, value in DEFAULT_SETTINGS:
        if key not in data:
            data[key] = detect_ollama_model() if key == "ollama_model" else value
    return data


def contact_card(settings: dict[str, str] | None = None) -> dict[str, str]:
    settings = settings or load_settings()
    return {
        "name": settings.get("human_contact_name", ""),
        "phone": settings.get("human_contact_phone", ""),
        "email": settings.get("human_contact_email", ""),
        "office": settings.get("human_contact_office", ""),
    }


_THINK_PATTERN = re.compile(
    r"<(think|thinking|reasoning)>.*?</\1>", re.IGNORECASE | re.DOTALL
)

# 用拼接构造，避免源码里的字面标签被编辑器或传输层当作标签吞掉
THINK_CLOSE_TAG = "<" + "/think" + ">"


def strip_reasoning(text: str) -> str:
    """剥离 deepseek-r1 等推理模型的内部推理段，并清理首尾空白。"""
    if not text:
        return ""
    cleaned = _THINK_PATTERN.sub("", text)
    if THINK_CLOSE_TAG in cleaned:
        cleaned = cleaned.split(THINK_CLOSE_TAG, 1)[1]
    return cleaned.strip()


# ------------------------------------------------------------ 三级调用器 --


def _origin_from_base(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/v1"):
        return base[:-3]
    return base


def _probe_http(url: str, timeout: float = PROBE_TIMEOUT) -> bool:
    """短超时探测本机或已配置接口是否可达，避免生成请求空等。"""
    if not url:
        return False
    request_obj = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request_obj, timeout=timeout) as response:
            return 200 <= getattr(response, "status", 200) < 500
    except Exception:
        return False


def _probe_ollama(base_url: str) -> bool:
    origin = _origin_from_base(base_url)
    base = (base_url or "").strip().rstrip("/")
    return _probe_http(origin + "/api/tags") or _probe_http(base + "/models")


def _call_openai_compat(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    timeout: float = CLOUD_TIMEOUT,
    extra: dict | None = None,
) -> str:
    """调用任意 OpenAI 兼容的 /chat/completions 接口。"""
    url = base_url.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages, "temperature": 0.4, "stream": False}
    if extra:
        body.update(extra)
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")

    request_obj = urllib.request.Request(url, data=payload, method="POST")
    request_obj.add_header("Content-Type", "application/json")
    if api_key:
        request_obj.add_header("Authorization", f"Bearer {api_key}")

    with urllib.request.urlopen(request_obj, timeout=timeout) as response:
        body = response.read().decode("utf-8", errors="replace")

    data = json.loads(body)
    choices = data.get("choices") or []
    content = ""
    if choices:
        content = (choices[0].get("message") or {}).get("content") or ""
    text = strip_reasoning(content)
    # 有些兼容接口只返回零宽字符或 BOM，不能将空白正文标为模型成功。
    return text if re.search(r"[^\s\u200b-\u200f\u2060\ufeff]", text) else ""


def _try_cloud(settings: dict[str, str], messages: list[dict]) -> tuple[str | None, str]:
    base = (settings.get("ai_api_base") or "").strip()
    key = (settings.get("ai_api_key") or "").strip()
    if not base or not key:
        return None, "云端未配置"
    try:
        text = _call_openai_compat(
            base, key, (settings.get("ai_model") or "deepseek-chat").strip(), messages, CLOUD_TIMEOUT
        )
        if text:
            return text, ""
        return None, "云端模型暂未返回内容"
    except Exception:  # 网络 / 鉴权 / 解析，一律静默降级
        return None, "云端接口暂不可达"


def _try_ollama(settings: dict[str, str], messages: list[dict]) -> tuple[str | None, str]:
    base = (settings.get("ollama_base") or "").strip()
    model = (settings.get("ollama_model") or "").strip()
    if not base or not model:
        return None, "本地模型未配置"
    if not _probe_ollama(base):
        return None, "本地模型不可用"
    try:
        text = _call_openai_compat(
            base, "ollama", model, messages, OLLAMA_TIMEOUT, extra={"think": False}
        )
        if text:
            return text, ""
        return None, "本地模型暂未返回内容"
    except Exception:
        return None, "本地模型暂未响应"


def generate_reply(
    messages: list[dict], settings: dict[str, str] | None = None
) -> tuple[str | None, str, str]:
    """三级降级调用，返回 (文本, 模式, 降级说明)。任何情况下都不抛异常。"""
    settings = settings or load_settings()
    mode = (settings.get("ai_mode") or "auto").strip()
    if mode not in AI_MODES:
        mode = "auto"

    reasons: list[str] = []

    if mode == "local_only":
        return None, "local", "当前为仅内置模式，本次未调用大模型，由内置知识库或表单规则作答。"

    if mode == "auto":
        text, reason = _try_cloud(settings, messages)
        if text:
            return text, "cloud", ""
        reasons.append(reason)

    text, reason = _try_ollama(settings, messages)
    if text:
        return text, "ollama", ""

    if mode == "ollama_only":
        return None, "local", f"仅模型模式失败：{reason}。已改用内置知识库或表单规则作答。"

    reasons.append(reason)
    detail = "；".join(r for r in reasons if r)
    return None, "local", f"{detail}。已改用内置知识库或表单规则作答。"


# ------------------------------------------------------------ 规则体检引擎 --


PRECHECK_RUBRIC_DIMS = (
    ("background", "立项背景", ("背景", "现状", "痛点", "问题", "需求", "针对", "意义")),
    ("objective", "研究目标", ("目标", "旨在", "拟构建", "拟开发", "拟解决", "构建", "优化", "压缩到", "提升")),
    ("method", "技术方案", ("内容", "方案", "路线", "方法", "算法", "模型", "系统", "架构", "实施", "计划", "调研")),
    ("innovation", "创新特色", ("创新", "协同", "智能", "轻量化", "融合", "动态", "自托管", "特色")),
    ("outcome", "预期成果", ("预期", "成果", "原型", "试点", "验证", "报告", "推广", "论文", "专利", "软件")),
)

STRUCTURE_WORDS = tuple(
    word for _, _, words in PRECHECK_RUBRIC_DIMS for word in words
)

ITEM_WEIGHTS = {
    "title": 15,
    "summary": 25,
    "category": 10,
    "team": 15,
    "budget": 20,
    "attachment": 15,
}


def evaluate_summary_rubric(summary: str) -> list[dict]:
    """按大创申报书 5 维解析量规评估简介覆盖度（Dai et al., 2024）。"""
    dims = []
    for key, label, words in PRECHECK_RUBRIC_DIMS:
        hits = [w for w in words if w in summary]
        dims.append({"key": key, "label": label, "covered": bool(hits), "hits": hits[:3]})
    return dims


def _item(key: str, label: str, status: str, detail: str, advice: str = "") -> dict:
    return {
        "key": key,
        "label": label,
        "status": status,  # pass / warn / fail
        "detail": detail,
        "advice": advice,
        "weight": ITEM_WEIGHTS[key],
    }


def run_precheck_rules(data: dict) -> dict:
    """确定性规则打分：0–100 分 + 6 项红黄绿诊断。"""
    title = (data.get("title") or "").strip()
    summary = (data.get("summary") or "").strip()
    category = (data.get("category") or "").strip()
    batch_max = data.get("batch_max")
    batch_name = (data.get("batch_name") or "").strip()
    member_count = int(data.get("member_count") or 1)
    has_attachment = bool(data.get("has_attachment"))
    try:
        budget = float(data.get("budget") or 0)
    except (TypeError, ValueError):
        budget = 0.0

    items: list[dict] = []

    # 1) 项目名称 6–40 字
    length = len(title)
    if length == 0:
        items.append(_item("title", "项目名称", "fail", "尚未填写项目名称",
                           "请填写 6–40 字的正式项目名称，避免使用「未命名」等占位词。"))
    elif length < 6:
        items.append(_item("title", "项目名称", "warn", f"仅 {length} 字，信息量偏少",
                           "建议 6–40 字，体现研究对象与创新点，例如「面向校园场景的智能垃圾分类引导系统」。"))
    elif length > 40:
        items.append(_item("title", "项目名称", "warn", f"{length} 字，超过 40 字",
                           "名称过长不易展示，建议压缩到 40 字以内并在简介中展开说明。"))
    else:
        items.append(_item("title", "项目名称", "pass", f"{length} 字，长度合规"))

    # 2) 项目简介：≥50 及格，≥120 且覆盖 ≥4/5 项大创解析量规更优
    summary_len = len(summary)
    rubric_dims = evaluate_summary_rubric(summary)
    covered_dims = [d for d in rubric_dims if d["covered"]]
    missing_labels = [d["label"] for d in rubric_dims if not d["covered"]]
    dim_total = len(rubric_dims)
    if summary_len == 0:
        items.append(_item("summary", "项目简介", "fail", "尚未填写项目简介",
                           "请补充不少于 50 字的简介，涵盖立项背景、研究目标、技术方案与预期成果。"))
    elif summary_len < 50:
        items.append(_item("summary", "项目简介", "fail", f"仅 {summary_len} 字，未达 50 字底线",
                           "简介至少 50 字；建议写到 120 字以上，覆盖大创 5 维解析量规要素。"))
    elif summary_len < 120:
        miss_tip = f"并补齐「{'、'.join(missing_labels[:3])}」" if missing_labels else "并细化实施步骤与量化指标"
        items.append(_item("summary", "项目简介", "warn",
                           f"{summary_len} 字，长度及格（量规覆盖 {len(covered_dims)}/{dim_total}）",
                           f"建议扩写到 120 字以上，{miss_tip}。"))
    elif len(covered_dims) < 4:
        items.append(_item("summary", "项目简介", "warn",
                           f"{summary_len} 字，5 维量规仅覆盖 {len(covered_dims)}/{dim_total}",
                           f"建议按大创评审量规补齐缺失要素：{'、'.join(missing_labels)}。"))
    else:
        items.append(_item("summary", "项目简介", "pass",
                           f"{summary_len} 字，5 维量规覆盖 {len(covered_dims)}/{dim_total}"))

    # 3) 项目类别
    from projects import PROJECT_CATEGORIES  # 延迟导入，避免循环依赖

    if category in PROJECT_CATEGORIES:
        items.append(_item("category", "项目类别", "pass", category))
    else:
        items.append(_item("category", "项目类别", "fail", "未选择有效的项目类别",
                           f"请从 {' / '.join(PROJECT_CATEGORIES)} 中选择一项。"))

    # 4) 团队人数 1–5
    if 1 <= member_count <= 5:
        items.append(_item("team", "团队人数", "pass", f"{member_count} 人"))
    else:
        items.append(_item("team", "团队人数", "fail", f"{member_count} 人，超出 1–5 人范围",
                           "团队（含负责人）上限 5 人，请精简成员或说明分工后调整。"))

    # 5) 经费预算
    if budget <= 0:
        items.append(_item("budget", "经费预算", "fail", "申请经费必须大于 0",
                           "请填写合理的预算金额，并与预算表中的科目明细保持一致。"))
    elif batch_max:
        limit = float(batch_max)
        ratio = budget / limit if limit else 0
        if budget > limit:
            items.append(_item("budget", "经费预算", "fail",
                               f"¥{budget:,.2f} 超过批次上限 ¥{limit:,.2f}",
                               f"请将申请经费压到 ¥{limit:,.2f} 以内，或调整支出结构。"))
        elif ratio > 0.95:
            items.append(_item("budget", "经费预算", "warn",
                               f"¥{budget:,.2f}，已占上限 {ratio:.0%}",
                               "接近批次上限，建议预留 5%–10% 余量，避免后期无法调整。"))
        else:
            items.append(_item("budget", "经费预算", "pass",
                               f"¥{budget:,.2f} / 上限 ¥{limit:,.2f}（{ratio:.0%}）"))
    else:
        items.append(_item("budget", "经费预算", "pass", f"¥{budget:,.2f}"))

    # 6) 附件
    if has_attachment:
        items.append(_item("attachment", "申报书附件", "pass", "已上传申报书草稿"))
    else:
        items.append(_item("attachment", "申报书附件", "warn", "尚未上传申报书草稿",
                           "建议先下载标准模板填写后上传（PDF / DOCX / PNG / JPG，≤10MB）。"))

    score = 0.0
    for item in items:
        if item["status"] == "pass":
            score += item["weight"]
        elif item["status"] == "warn":
            score += item["weight"] * 0.5
    score = int(round(score))

    advice = [item["advice"] for item in items if item["status"] != "pass" and item["advice"]]
    if not advice:
        advice = ["各项指标均达标，可以提交评审；建议再通读一遍申报书正文的论证逻辑。"]

    if score >= 90:
        level = "优秀"
    elif score >= 80:
        level = "良好"
    elif score >= 60:
        level = "待改进"
    else:
        level = "风险较高"

    return {
        "score": score,
        "level": level,
        "items": items,
        "rubric_dims": rubric_dims,
        "rubric_coverage": f"{len(covered_dims)}/{dim_total}",
        "advice": advice,
        "batch_name": batch_name,
    }


PRECHECK_SYSTEM_PROMPT = (
    "你是高校大学生创新创业训练计划（大创）申报指导专家。请严格依据传入的 6 项规范体检结果与"
    "5 维解析量规（立项背景、研究目标、技术方案、创新特色、预期成果），优先针对扣分项与缺失维度，"
    "给出 3–4 条具体、可执行的形成性修改建议，每条不超过 45 字，用「1. 2. 3.」编号，"
    "不要复述原文，不要编造政策条款或经费数字。"
)


def build_local_deep_advice(data: dict, rules: dict | None = None) -> str:
    """根据表单字段与规则体检结果生成本地申报建议，不调用大模型。"""
    rules = rules or run_precheck_rules(data)
    lines: list[str] = []
    for item in rules.get("items", []):
        if item.get("status") != "pass" and item.get("advice"):
            lines.append(item["advice"])
    missing = [d["label"] for d in rules.get("rubric_dims", []) if not d.get("covered")]
    if missing:
        lines.append("项目简介建议补齐这些要素：" + "、".join(missing) + "。")
    if not lines:
        lines.append("当前表单规范项已达标，建议再核对申报书正文的论证是否完整、经费测算是否与进度安排一致。")
    numbered = [f"{idx}. {text}" for idx, text in enumerate(lines[:4], start=1)]
    return "\n".join(numbered)


def ai_polish_advice(
    data: dict, settings: dict, rules: dict | None = None
) -> tuple[str | None, str, str]:
    """注入解析式量规诊断结果并调用三级引擎生成形成性建议；失败时回落表单规则正文。"""
    summary = (data.get("summary") or "")[:600]
    rubric_lines = ""
    if rules:
        weak = [
            f"{it['label']}({it['status']}：{it['detail']})"
            for it in rules.get("items", [])
            if it.get("status") != "pass"
        ]
        missing = [d["label"] for d in rules.get("rubric_dims", []) if not d.get("covered")]
        rubric_lines = (
            f"\n量规基线：{rules.get('score', 0)} 分（{rules.get('level', '')}），"
            f"5 维覆盖 {rules.get('rubric_coverage', '0/5')}"
            + (f"\n缺失量规维度：{'、'.join(missing)}" if missing else "\n缺失量规维度：无")
            + (f"\n待改规范项：{'；'.join(weak)}" if weak else "\n待改规范项：无")
        )
    prompt = (
        f"项目名称：{data.get('title') or '（空）'}\n"
        f"项目类别：{data.get('category') or '（空）'}\n"
        f"申请经费：{data.get('budget') or 0}\n"
        f"团队人数：{data.get('member_count') or 1}\n"
        f"项目简介：{summary or '（空）'}"
        f"{rubric_lines}\n"
        "请给出针对性改进建议。"
    )
    messages = [
        {"role": "system", "content": PRECHECK_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    text, mode, notice = generate_reply(messages, settings)
    if text:
        return text, mode, ""
    local_text = build_local_deep_advice(data, rules)
    local_notice = notice or "本次依据表单规则生成建议，未使用大模型。"
    if "表单规则" not in local_notice and "内置" not in local_notice:
        local_notice = local_notice.rstrip("。") + "。本次建议来自表单规则，不是大模型输出。"
    return local_text, "local", local_notice


# ------------------------------------------------------------ 政策 FAQ 库 --


QA_CATEGORIES = [
    {"key": "doc", "title": "文档格式与模板规范"},
    {"key": "process", "title": "申报条件与流程节点"},
    {"key": "budget", "title": "经费预算与报销规则"},
    {"key": "other", "title": "其他疑问 / 转人工咨询"},
]

FAQ = [
    {
        "id": 1, "category": "doc",
        "question": "申报书模板在哪里下载？",
        "answer": "登录后进入「项目申报」页面，点击顶部的「下载标准申报书模板 (.docx)」按钮即可直接下载；"
                  "模板含项目基本信息表、立项依据、研究内容、进度安排与经费预算说明五部分。",
        "keywords": ["模板", "下载", "申报书", "docx", "word", "表格"],
    },
    {
        "id": 2, "category": "doc",
        "question": "申报需要上传哪些材料？",
        "answer": "至少上传填写完成的申报书正文；如有调研问卷、原型照片、专利受理书等佐证材料，"
                  "可合并为 PDF 或按页拍照后一并上传。附件为可选项，但评审时缺少附件通常会被建议补充。",
        "keywords": ["材料", "上传", "附件", "佐证", "需要什么"],
    },
    {
        "id": 3, "category": "doc",
        "question": "附件支持哪些格式和大小？",
        "answer": "仅支持 .pdf、.docx、.png、.jpg 四种格式（不区分大小写），单个文件不超过 10MB。"
                  "不符合格式或超限的文件会被直接拒绝，不会写入服务器。",
        "keywords": ["格式", "大小", "10mb", "附件", "exe", "支持"],
    },
    {
        "id": 4, "category": "doc",
        "question": "项目名称和简介有字数要求吗？",
        "answer": "项目名称建议 6–40 字；项目简介提交评审时不少于 50 字，建议写到 120 字以上，"
                  "并覆盖背景、研究内容、技术路线与预期成果等结构要素，可视化体检仪表盘会逐项提示。",
        "keywords": ["字数", "名称", "简介", "多少字", "要求", "长度"],
    },
    {
        "id": 5, "category": "doc",
        "question": "进度安排怎么写才规范？",
        "answer": "建议按四到五个阶段填写，每阶段写明时间区间、主要工作任务与阶段成果，"
                  "并与经费使用节奏保持一致，便于中期检查和结题验收时对照。",
        "keywords": ["进度", "阶段", "安排", "时间", "计划"],
    },
    {
        "id": 6, "category": "process",
        "question": "现在有哪些批次可以申报？",
        "answer": "进入「项目申报」页面，批次下拉框只列出管理员设置为「开放中」的批次，"
                  "每个批次会标明起止时间与单项经费上限；没有可选批次说明当前未开放申报。",
        "keywords": ["批次", "申报", "开放", "什么时候", "截止"],
    },
    {
        "id": 7, "category": "process",
        "question": "项目申报的完整流程是什么？",
        "answer": "共 5 步：申报提交 → 导师评审 → 立项审批 → 中期实施 → 结题归档。"
                  "项目详情页顶部的横向进度条会实时标出当前所处节点。",
        "keywords": ["流程", "步骤", "评审", "立项", "结题", "几步"],
    },
    {
        "id": 8, "category": "process",
        "question": "申报被退回后还能修改吗？",
        "answer": "可以。项目状态为「已退回」时，负责人可继续编辑申报材料并重新提交评审，"
                  "退回原因会记录在项目详情的操作时间线中。",
        "keywords": ["退回", "修改", "重新提交", "驳回", "不过"],
    },
    {
        "id": 9, "category": "process",
        "question": "团队成员最多几人，怎么邀请？",
        "answer": "含项目负责人在内最多 5 人。负责人在项目详情页输入队友的 12 位学号发起邀请，"
                  "对方在「通知中心」同意后即成为正式成员；待确认的邀请也计入 5 人上限。",
        "keywords": ["团队", "成员", "人数", "邀请", "组队", "队友"],
    },
    {
        "id": 10, "category": "process",
        "question": "谁可以查看我的申报书？",
        "answer": "项目负责人、已加入或受邀的团队成员、指导教师与系统管理员可以查看；"
                  "未加入该项目的其他学生访问会返回 403 无权访问。",
        "keywords": ["查看", "权限", "谁能看", "隐私", "别人"],
    },
    {
        "id": 11, "category": "budget",
        "question": "项目经费上限是多少？",
        "answer": "上限由所属申报批次决定，单个项目申请经费必须大于 0 且不超过批次规定的单项上限；"
                  "具体金额可在「项目申报」页面的批次下拉框中查看。",
        "keywords": ["经费", "上限", "预算", "额度", "限额"],
    },
    {
        "id": 12, "category": "budget",
        "question": "经费预算表怎么填？",
        "answer": "按设备与材料费、测试与加工费、图书与资料费、差旅与调研费、其他五类分项填写，"
                  "每项需写清测算依据（单价 × 数量）和用途，合计应等于申请经费总额。",
        "keywords": ["预算", "填写", "科目", "经费", "明细"],
    },
    {
        "id": 13, "category": "budget",
        "question": "报销需要准备哪些材料？",
        "answer": "需要合规发票（抬头与税号正确）、采购清单或验收单，以及项目支出记录；"
                  "发票日期应在项目执行期内，具体受理窗口以学院通知为准。",
        "keywords": ["报销", "发票", "材料", "流程", "怎么报"],
    },
    {
        "id": 14, "category": "budget",
        "question": "经费可以中途调整吗？",
        "answer": "预算科目之间的调整需经指导教师同意；申请经费总额的调整须报学院审批，"
                  "调整后仍不得超过批次上限，并在系统支出记录中留痕。",
        "keywords": ["调整", "变更", "预算", "超支", "改"],
    },
    {
        "id": 15, "category": "budget",
        "question": "经费结余怎么处理？",
        "answer": "结题时须据实说明结余原因，剩余经费按学院规定退回，不得虚列支出或突击采购。",
        "keywords": ["结余", "剩余", "花不完", "退回", "少花"],
    },
    {
        "id": 16, "category": "other",
        "question": "忘记登录密码怎么办？",
        "answer": "系统不提供在线自助找回。请携带学生证或工号联系管理员人工核验身份后重置，"
                  "学生重置结果为学号后 6 位（教职工为 123456），登录后请立即修改。",
        "keywords": ["密码", "忘记", "重置", "登录不了", "找回"],
    },
    {
        "id": 17, "category": "other",
        "question": "注册提示学号与姓名核验未通过怎么办？",
        "answer": "说明学院名册尚未录入你的记录，或姓名与名册不一致。请联系管理员在「名册管理」中"
                  "补充或更正后再注册，系统会拿学号与姓名逐字比对。",
        "keywords": ["注册", "核验", "名册", "学号", "姓名", "通不过"],
    },
    {
        "id": 18, "category": "other",
        "question": "还有其他问题该找谁？",
        "answer": "请联系创新创业学院教务办或系统管理员进行人工咨询。"
                  "具体受理安排以学院通知为准，本页仅提供咨询指引。",
        "keywords": ["联系", "转人工", "老师", "咨询", "电话", "邮箱", "找谁"],
    },
    {
        "id": 19, "category": "other",
        "question": "系统里的 AI 建议能替代老师评审吗？",
        "answer": "不能。AI 体检只做格式与完整性辅助检查，评审结论以指导教师与学院的正式评审意见为准。",
        "keywords": ["ai", "建议", "评审", "替代", "算数"],
    },
]

CATEGORY_TITLE = {item["key"]: item["title"] for item in QA_CATEGORIES}

QA_QUICK_QUESTIONS = {
    "doc": ["申报书模板在哪里下载？", "附件支持哪些格式和大小？", "项目名称和简介有字数要求吗？"],
    "process": ["项目申报的完整流程是什么？", "团队成员最多几人，怎么邀请？", "申报被退回后还能修改吗？"],
    "budget": ["项目经费上限是多少？", "经费预算表怎么填？", "报销需要准备哪些材料？"],
    "other": ["忘记登录密码怎么办？", "注册提示学号与姓名核验未通过怎么办？", "还有其他问题该找谁？"],
}

HANDOFF_INTENTS = (
    "转人工", "人工客服", "找老师", "联系老师", "联系管理员", "咨询老师",
    "忘记密码", "找客服", "联系客服", "打电话",
)
QA_THRESHOLD = 2.8
RAG_CONTEXT_THRESHOLD = 2.4
BM25_K1 = 1.5
BM25_B = 0.75
_BM25_STOP_BIGRAMS = frozenset({
    "多少", "怎么", "什么", "哪些", "可以", "请问", "哪里", "是否", "需要", "应该",
    "怎样", "如何", "还是", "或者", "这个", "那个", "一下", "我们", "你们", "他们",
})


def _bigrams(text: str) -> set[str]:
    cleaned = re.sub(r"[\s\W_]+", "", (text or "").lower())
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def _tokenize_for_bm25(text: str) -> list[str]:
    """中文字符二元组 + 英文/数字词元分词器（过滤高频通用疑问词，零外部依赖）。"""
    lowered = (text or "").lower()
    ascii_terms = re.findall(r"[a-z0-9]+", lowered)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    tokens: list[str] = list(ascii_terms)
    for run in cjk_runs:
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(
                bg for bg in (run[i:i + 2] for i in range(len(run) - 1))
                if bg not in _BM25_STOP_BIGRAMS
            )
    return tokens


def _build_bm25_index(entries: list[dict]) -> dict:
    """预计算政策语料库的文档词频、文档长度与 IDF 表。"""
    docs: list[Counter] = []
    doc_lens: list[int] = []
    df: Counter = Counter()
    for entry in entries:
        text = " ".join(
            [entry["question"], entry["question"], " ".join(entry["keywords"]), entry["answer"]]
        )
        toks = _tokenize_for_bm25(text)
        tf = Counter(toks)
        docs.append(tf)
        doc_lens.append(len(toks) or 1)
        for term in tf:
            df[term] += 1
    n_docs = len(entries) or 1
    avgdl = sum(doc_lens) / n_docs
    idf = {
        term: math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0)
        for term, freq in df.items()
    }
    return {"docs": docs, "doc_lens": doc_lens, "avgdl": avgdl, "idf": idf}


_BM25_INDEX = _build_bm25_index(FAQ)


def _bm25_score(query_tokens: list[str], doc_index: int) -> float:
    """标准 Okapi BM25 相关性得分。"""
    if not query_tokens:
        return 0.0
    tf_map = _BM25_INDEX["docs"][doc_index]
    dl = _BM25_INDEX["doc_lens"][doc_index]
    avgdl = _BM25_INDEX["avgdl"]
    idf_map = _BM25_INDEX["idf"]
    total = 0.0
    for term in set(query_tokens):
        freq = tf_map.get(term, 0)
        if not freq:
            continue
        idf = idf_map.get(term, 0.0)
        denom = freq + BM25_K1 * (1.0 - BM25_B + BM25_B * dl / avgdl)
        total += idf * (freq * (BM25_K1 + 1.0)) / denom
    return total


def score_faq(question: str, entry: dict, category: str = "", doc_index: int | None = None) -> float:
    """BM25 + 精准关键词 + 字符二元组 Jaccard 混合相关性评分。"""
    q = (question or "").lower()
    if doc_index is None:
        doc_index = next((idx for idx, item in enumerate(FAQ) if item["id"] == entry["id"]), 0)

    bm25 = _bm25_score(_tokenize_for_bm25(q), doc_index)
    keyword_hits = sum(1 for kw in entry["keywords"] if kw.lower() in q)
    q_bi = _bigrams(q)
    a_bi = _bigrams(entry["question"] + entry["answer"])
    union = q_bi | a_bi
    jaccard = len(q_bi & a_bi) / len(union) if union else 0.0

    # 仅在存在实际词项或语义重叠时才叠加分类先验，防止跨领域无关提问借分类加分越过阈值
    has_signal = bm25 > 0.35 or keyword_hits > 0 or jaccard >= 0.08
    bonus = 0.6 if (has_signal and category and entry["category"] == category) else 0.0
    return bm25 * 0.45 + keyword_hits * 1.8 + jaccard * 2.5 + bonus


def retrieve_faq_candidates(
    question: str, category: str = "", top_k: int = 3
) -> list[tuple[dict, float]]:
    """按混合评分降序召回 Top-K 政策条目，供 RAG 上下文注入与本地兜底复用。"""
    scored = [
        (entry, score_faq(question, entry, category, idx))
        for idx, entry in enumerate(FAQ)
    ]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]


def search_faq(question: str, category: str = "") -> tuple[dict | None, float]:
    """置信度门控检索：低于 QA_THRESHOLD 时返回 None，触发选择性拒答。"""
    candidates = retrieve_faq_candidates(question, category, top_k=1)
    if not candidates:
        return None, 0.0
    best_entry, best_score = candidates[0]
    if best_score >= QA_THRESHOLD:
        return best_entry, best_score
    return None, best_score


def _build_rag_context(candidates: list[tuple[dict, float]]) -> str:
    """将高置信度召回政策条目拼装为大模型事实锚定上下文。"""
    relevant = [
        f"- [{CATEGORY_TITLE.get(entry['category'], '')}] {entry['question']}：{entry['answer']}"
        for entry, score in candidates
        if score >= RAG_CONTEXT_THRESHOLD
    ]
    if not relevant:
        return ""
    return "\n已检索到的本校大创政策参考条款（优先据此作答，严禁超出范围编造）：\n" + "\n".join(relevant)


QA_SYSTEM_PROMPT = (
    "你是「大学生创新创业项目管理系统」的政策答疑助手，服务对象是本校学生。\n"
    "硬性约束（必须遵守）：\n"
    "1. 只能依据高校大学生创新创业训练计划的通行申报规则作答，严禁编造政策条款、金额、"
    "日期、截止时间或审批流程。\n"
    "2. 不确定、超出知识范围、或涉及个别同学特殊情况的，必须在回复开头输出 [NEED_HUMAN]，"
    "并用一句话说明需要人工确认，不要给出猜测性结论。\n"
    "3. 回答控制在 200 字以内，分点说明，语气简洁专业。\n"
    "4. 你无权查询任何学生的账号、成绩或项目状态，遇到此类请求一律转人工。"
)


# ------------------------------------------------------------------ 路由 --


@ai_bp.route("/ai/qa")
@login_required
def qa_page():
    settings = load_settings()
    return render_template(
        "ai/qa.html",
        categories=QA_CATEGORIES,
        quick_questions=QA_QUICK_QUESTIONS,
        contact=contact_card(settings),
        mode_title=AI_MODE_TITLES.get((settings.get("ai_mode") or "auto"), ""),
        faq_count=len(FAQ),
    )


@ai_bp.route("/api/ai/precheck", methods=["POST"])
@login_required
def api_precheck():
    payload = request.get_json(silent=True) or {}
    settings = load_settings()

    try:
        batch = None
        batch_id = payload.get("batch_id")
        with _db() as conn:
            if batch_id:
                row = conn.execute(
                    "SELECT id, name, max_budget FROM batches WHERE id = ?", (batch_id,)
                ).fetchone()
                batch = dict(row) if row else None

        data = {
            "title": payload.get("title"),
            "summary": payload.get("summary"),
            "category": payload.get("category"),
            "budget": payload.get("budget"),
            "member_count": payload.get("member_count") or 1,
            "has_attachment": payload.get("has_attachment"),
            "batch_max": batch["max_budget"] if batch else None,
            "batch_name": batch["name"] if batch else "",
        }

        rules = run_precheck_rules(data)
        ai_advice = None
        mode, mode_label, notice = "local", LOCAL_RULE_LABEL, ""

        if payload.get("deep"):
            ai_advice, mode, notice = ai_polish_advice(data, settings, rules)
            mode_label = LOCAL_RULE_LABEL if mode == "local" else MODE_LABELS.get(mode, LOCAL_RULE_LABEL)
            if notice is None:
                notice = ""
            source = mode_label
            basis = "表单字段与 6 项规范、5 维量规体检结果"
        else:
            notice = "当前为快速体检（仅内置 6 项规范与 5 维量规）。点击「获取申报建议」可生成针对性修改意见。"
            source = LOCAL_RULE_LABEL
            basis = "表单字段与内置规范规则"

        return jsonify(
            {
                "ok": True,
                "score": rules["score"],
                "level": rules["level"],
                "items": rules["items"],
                "rubric_dims": rules["rubric_dims"],
                "rubric_coverage": rules["rubric_coverage"],
                "advice": rules["advice"],
                "ai_advice": ai_advice,
                "mode": mode,
                "mode_label": mode_label,
                "fallback_notice": notice,
                "batch_name": rules["batch_name"],
                "source": source,
                "basis": basis,
            }
        )
    except Exception as exc:  # 兜底：绝不让前端拿到 500
        current_app.logger.exception("precheck failed")
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "体检服务暂时不可用，请稍后重试",
                    "detail": type(exc).__name__,
                    "mode": "local",
                    "mode_label": MODE_LABELS["local"],
                }
            ),
            200,
        )


@ai_bp.route("/api/ai/qa", methods=["POST"])
@login_required
def api_qa():
    payload = request.get_json(silent=True) or {}
    question = (payload.get("question") or "").strip()
    category = (payload.get("category") or "").strip()
    settings = load_settings()
    contact = contact_card(settings)

    if not question:
        return jsonify({"ok": False, "error": "请输入你的问题"}), 200

    def handoff(
        answer: str,
        mode: str = "local",
        notice: str = "",
        *,
        confidence: float | None = None,
        retrieval_method: str | None = None,
    ) -> dict:
        body = {
            "ok": True,
            "answer": answer,
            "handoff": True,
            "mode": mode,
            "mode_label": MODE_LABELS.get(mode, MODE_LABELS["local"]),
            "fallback_notice": notice,
            "contact": contact,
            "source": MODE_LABELS.get(mode, MODE_LABELS["local"]),
            "basis": "问题超出可自动作答范围，需人工确认",
            "human_guide": HUMAN_GUIDE,
        }
        if confidence is not None:
            body["confidence"] = round(confidence, 2)
        if retrieval_method:
            body["retrieval_method"] = retrieval_method
        return body

    try:
        # 1) 显式要求人工 / 忘记密码，直接转人工，不惊动大模型
        lowered = question.lower()
        if any(intent in lowered for intent in HANDOFF_INTENTS):
            return jsonify(
                handoff(
                    "该问题涉及个人账号或需要人工判断，系统不作推断。" + HUMAN_GUIDE
                )
            )

        # 2) 前置检索置信度门控：混合分低于 QA_THRESHOLD 时不调大模型，直接拒答转人工
        candidates = retrieve_faq_candidates(question, category, top_k=3)
        best_entry, best_score = candidates[0] if candidates else (None, 0.0)
        if best_entry is None or best_score < QA_THRESHOLD:
            return jsonify(
                handoff(
                    "抱歉，这个问题不在内置的大创政策知识库范围内，为避免误导，系统不会给出猜测性回答。"
                    + HUMAN_GUIDE,
                    "local",
                    f"前置检索置信度 {best_score:.2f} 低于阈值 {QA_THRESHOLD:.1f}，已直接拦截转人工（未调用大模型）。",
                    confidence=best_score,
                    retrieval_method="BM25+CharBigram Gate",
                )
            )

        # 3) 置信度达标后，拼装 Top-3 轻量 RAG 锚定上下文并走三级引擎（保留 [NEED_HUMAN] 二次兜底）
        rag_context = _build_rag_context(candidates)
        messages = [
            {
                "role": "system",
                "content": QA_SYSTEM_PROMPT
                + (f"\n当前问题所属分类：{CATEGORY_TITLE.get(category, '未分类')}" if category else "")
                + rag_context,
            },
            {"role": "user", "content": question},
        ]
        text, mode, notice = generate_reply(messages, settings)

        if text:
            if NEED_HUMAN_MARK in text:
                cleaned = text.replace(NEED_HUMAN_MARK, "").strip()
                return jsonify(
                    handoff(
                        cleaned or ("该问题需要人工确认。" + HUMAN_GUIDE),
                        mode,
                        "大模型判断该问题超出可答范围，已自动转人工。",
                        confidence=best_score,
                        retrieval_method="BM25+CharBigram RAG",
                    )
                )
            source_label = MODE_LABELS.get(mode, MODE_LABELS["local"])
            return jsonify(
                {
                    "ok": True,
                    "answer": text,
                    "handoff": False,
                    "mode": mode,
                    "mode_label": source_label,
                    "fallback_notice": "",
                    "matched": best_entry["question"],
                    "confidence": round(best_score, 2),
                    "retrieval_method": "BM25+CharBigram RAG",
                    "contact": contact,
                    "source": source_label,
                    "basis": best_entry["question"],
                    "evidence": best_entry["answer"],
                    "human_guide": HUMAN_GUIDE,
                }
            )

        # 4) 云端/Ollama 不可达或仅本地模式时，返回前置检索命中的政策条目，并标明本地来源
        local_notice = notice or "本次由内置知识库作答，未使用大模型。"
        return jsonify(
            {
                "ok": True,
                "answer": best_entry["answer"],
                "handoff": False,
                "mode": "local",
                "mode_label": MODE_LABELS["local"],
                "fallback_notice": local_notice,
                "model_unavailable": (settings.get("ai_mode") or "").strip() == "ollama_only",
                "matched": best_entry["question"],
                "confidence": round(best_score, 2),
                "retrieval_method": "BM25+CharBigram",
                "contact": contact,
                "source": MODE_LABELS["local"],
                "basis": best_entry["question"],
                "evidence": best_entry["answer"],
                "human_guide": HUMAN_GUIDE,
            }
        )
    except Exception as exc:
        current_app.logger.exception("qa failed")
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "答疑服务暂时不可用，请稍后重试",
                    "detail": type(exc).__name__,
                    "handoff": True,
                    "contact": contact,
                    "human_guide": HUMAN_GUIDE,
                    "source": MODE_LABELS["local"],
                    "basis": "答疑服务异常，需人工确认",
                }
            ),
            200,
        )


@ai_bp.route("/admin/settings", methods=["GET", "POST"])
@role_required("admin")
def admin_settings():
    settings = load_settings()

    if request.method == "POST":
        mode = (request.form.get("ai_mode") or "auto").strip()
        if mode not in AI_MODES:
            mode = "auto"

        api_base = (request.form.get("ai_api_base") or "").strip()
        api_key = (request.form.get("ai_api_key") or "").strip()
        clear_key = bool(request.form.get("clear_api_key"))
        ai_model = (request.form.get("ai_model") or "").strip() or "deepseek-chat"
        ollama_base = (request.form.get("ollama_base") or "").strip()
        ollama_model = (request.form.get("ollama_model") or "").strip() or detect_ollama_model()

        errors = []
        for label, value in (("云端 API 地址", api_base), ("本地 Ollama 地址", ollama_base)):
            if value and not (value.startswith("http://") or value.startswith("https://")):
                errors.append(f"{label}必须以 http:// 或 https:// 开头")

        if not clear_key and not api_key:
            api_key = settings.get("ai_api_key", "")

        if errors:
            for message in errors:
                flash(message, "error")
            return redirect(url_for("ai.admin_settings"))

        updates = {
            "ai_mode": mode,
            "ai_api_base": api_base,
            "ai_api_key": "" if clear_key else api_key,
            "ai_model": ai_model,
            "ollama_base": ollama_base,
            "ollama_model": ollama_model,
            "human_contact_name": (request.form.get("human_contact_name") or "").strip(),
            "human_contact_phone": (request.form.get("human_contact_phone") or "").strip(),
            "human_contact_email": (request.form.get("human_contact_email") or "").strip(),
            "human_contact_office": (request.form.get("human_contact_office") or "").strip(),
        }

        with _db() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO system_settings (key, value) VALUES (?, ?)",
                list(updates.items()),
            )

        flash("系统配置已保存，登录页与 AI 转人工卡片将立即同步", "success")
        return redirect(url_for("ai.admin_settings"))

    return render_template(
        "admin/settings.html",
        settings=settings,
        modes=AI_MODES,
        mode_titles=AI_MODE_TITLES,
        presets=PRESETS,
        detected_model=detect_ollama_model(),
    )