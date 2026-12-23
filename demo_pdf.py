"""离线中文演示 PDF 生成模块（仅 Python 标准库）。

两份演示申报书附件由真实的种子项目数据生成：

1. 优先读取本机中文字体，把实际用到的字形轮廓以 Type3 字体写入 PDF，
   生成的 PDF 自带字形轮廓，阅读器无需再依赖系统中文字体；
2. 若本机找不到可用中文字体，则回退到 PDF 标准中文 CID 字体
   STSong-Light（UniGB-UCS2-H）并附带 ToUnicode 映射，仍可离线生成与检索；
3. 不使用任何网络、第三方包或固定 UTF-8 路径，兼容中文/空格项目路径。

本模块只负责“由项目数据生成 PDF 字节”，是否覆盖附件由 db.py 根据
旧版预置文件签名与数据库种子记录判断，避免误覆盖用户替换的附件。
"""

from __future__ import annotations

import hashlib
import os
import struct
from typing import Callable, Iterable, Iterator


PDF_MARKER = b"DACHUANG_PRESET_PDF_V2"

PRESET_FILENAMES = ("demo_apply_pending.pdf", "demo_apply_approved.pdf")

STATUS_LABELS = {
    "draft": "草稿",
    "pending_review": "待导师评审",
    "pending_approval": "待学院终审",
    "returned": "已退回修改",
    "approved": "已批准立项",
    "rejected": "未通过",
    "final_submitted": "结题待验收",
    "completed": "已结题",
}

# 由 bc3c537 的 db.py 中 _build_demo_pdf 对 DEMO_PDF_SPECS 逐项生成，
# 固定完整文件的 SHA-256，不从用户附件或备份推断原件。
_LEGACY_PDF_SHA256 = {
    "demo_apply_pending.pdf": "90fface9e111f98a2e60edf3dacefbefede7e930284eea9ff3426752bded1f85",
    "demo_apply_approved.pdf": "3d8f37378c2c9a6224cf50747998e4ae5e9b517d20d8363508a8661de38c07ff",
}

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simfang.ttf",
    r"C:\Windows\Fonts\simkai.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
)


class _FontError(Exception):
    """字体缺失、格式不支持或缺少字形时抛出，用于切换到下一个方案。"""


def _sanitize_text(text: str) -> str:
    """原样保留项目文本。

    新 PDF 模板本身不包含任何英文自动生成标注（旧版模板的
    “Generated automatically by db.init_db” 只存在于历史文件识别逻辑中），
    因此这里不再对项目 title/category/summary 等业务文本做中文同义替换或
    英文短语过滤，确保 PDF 内容与种子/数据库记录完全一致。
    """
    return str(text or "")


def _normalize_project(project: dict) -> dict:
    try:
        budget = float(project.get("budget_total", 0) or 0)
    except (TypeError, ValueError):
        budget = 0.0
    raw_status = str(project.get("status") or "").strip()
    return {
        "title": _sanitize_text(project.get("title")) or "未命名项目",
        "category": _sanitize_text(project.get("category")),
        "batch_name": _sanitize_text(project.get("batch_name")),
        "leader_username": _sanitize_text(project.get("leader_username")),
        "budget_total": budget,
        "status_label": STATUS_LABELS.get(raw_status, "已立项"),
        "summary": _sanitize_text(project.get("summary")) or "暂无项目简介。",
    }


def is_new_preset_pdf(data: bytes) -> bool:
    """判断文件是否为本模块生成的当前版本预置 PDF。"""
    if not data or not data.startswith(b"%PDF-"):
        return False
    return PDF_MARKER in data[:256]


def is_legacy_generated_demo_pdf(filename: str, data: bytes) -> bool:
    """仅识别文件名和完整内容都匹配的两份官方旧预置 PDF。"""
    expected = _LEGACY_PDF_SHA256.get(filename)
    return bool(expected and data and hashlib.sha256(data).hexdigest() == expected)


# ---------------------------------------------------------------- 字体解析 --


def _font_candidates() -> Iterator[str]:
    override = os.environ.get("DACHUANG_DEMO_PDF_FONT", "").strip()
    paths = ([override] if override else []) + list(_FONT_CANDIDATES)
    seen: set[str] = set()
    for path in paths:
        if path and path not in seen and os.path.isfile(path):
            seen.add(path)
            yield path


class _TrueTypeFont:
    """只读 TrueType/OpenType(TTF/TTC) 解析器，提取 cmap、hmtx 与 glyf。"""

    def __init__(self, path: str) -> None:
        self.path = path
        with open(path, "rb") as fh:
            self.data = fh.read()
        d = self.data
        if len(d) < 12:
            raise _FontError("字体文件过短")
        base = 0
        if d[:4] == b"ttcf":
            if len(d) < 16:
                raise _FontError("TTC 头部不完整")
            base = struct.unpack(">I", d[12:16])[0]
        if base + 12 > len(d):
            raise _FontError("字体表目录越界")
        version, num_tables = struct.unpack(">IH", d[base:base + 6])
        if version not in (0x00010000, 0x74727565):
            raise _FontError("不是 TrueType 字体")
        self.tables: dict[str, tuple[int, int]] = {}
        for i in range(num_tables):
            off = base + 12 + i * 16
            if off + 16 > len(d):
                raise _FontError("字体表记录不完整")
            tag, _checksum, toff, tlen = struct.unpack(">4sIII", d[off:off + 16])
            self.tables[tag.decode("latin-1")] = (toff, tlen)
        for required in ("head", "maxp", "hhea", "hmtx", "cmap", "loca", "glyf"):
            if required not in self.tables:
                raise _FontError(f"字体缺少 {required} 表")
        head = self.tables["head"][0]
        self.units_per_em = struct.unpack(">H", d[head + 18:head + 20])[0]
        if not self.units_per_em:
            raise _FontError("unitsPerEm 无效")
        self.index_to_loc = struct.unpack(">h", d[head + 50:head + 52])[0]
        self.bbox = struct.unpack(">hhhh", d[head + 36:head + 44])
        maxp = self.tables["maxp"][0]
        self.num_glyphs = struct.unpack(">H", d[maxp + 4:maxp + 6])[0]
        hhea = self.tables["hhea"][0]
        self.num_hmetrics = struct.unpack(">H", d[hhea + 34:hhea + 36])[0]
        self._parse_cmap()
        self._char_gid_cache: dict[str, int] = {}
        self._glyph_cache: dict[int, list[list[tuple[float, float, bool]]]] = {}
        self._adv_cache: dict[int, int] = {}

    def _parse_cmap(self) -> None:
        d = self.data
        cmap_off, _cmap_len = self.tables["cmap"]
        _version, nsub = struct.unpack(">HH", d[cmap_off:cmap_off + 4])
        fmt4 = None
        for i in range(nsub):
            pid, eid, soff = struct.unpack(">HHI", d[cmap_off + 4 + i * 8:cmap_off + 12 + i * 8])
            fmt = struct.unpack(">H", d[cmap_off + soff:cmap_off + soff + 2])[0]
            if fmt == 4 and pid == 3 and eid == 1:
                fmt4 = cmap_off + soff
                break
            if fmt == 4 and fmt4 is None:
                fmt4 = cmap_off + soff
        if fmt4 is None:
            raise _FontError("字体缺少可用的 format 4 cmap")
        self._cmap4 = fmt4
        seg_count = struct.unpack(">H", d[fmt4 + 6:fmt4 + 8])[0] // 2
        end_o = fmt4 + 14
        start_o = end_o + seg_count * 2 + 2
        delta_o = start_o + seg_count * 2
        range_o = delta_o + seg_count * 2
        self._segments: list[tuple[int, int, int, int, int]] = []
        for i in range(seg_count):
            end = struct.unpack(">H", d[end_o + i * 2:end_o + i * 2 + 2])[0]
            start = struct.unpack(">H", d[start_o + i * 2:start_o + i * 2 + 2])[0]
            delta = struct.unpack(">h", d[delta_o + i * 2:delta_o + i * 2 + 2])[0]
            ro = struct.unpack(">H", d[range_o + i * 2:range_o + i * 2 + 2])[0]
            self._segments.append((start, end, delta, ro, range_o + i * 2))

    def gid(self, ch: str) -> int:
        cached = self._char_gid_cache.get(ch)
        if cached is not None:
            return cached
        cp = ord(ch)
        gid = 0
        if cp <= 0xFFFF:
            d = self.data
            for start, end, delta, ro, ro_pos in self._segments:
                if start <= cp <= end:
                    if ro == 0:
                        gid = (cp + delta) & 0xFFFF
                    else:
                        addr = ro_pos + ro + (cp - start) * 2
                        if addr + 2 <= len(d):
                            raw = struct.unpack(">H", d[addr:addr + 2])[0]
                            gid = 0 if raw == 0 else (raw + delta) & 0xFFFF
                    break
        self._char_gid_cache[ch] = gid
        return gid

    def _glyph_range(self, gid: int) -> tuple[int, int]:
        d = self.data
        loca_off = self.tables["loca"][0]
        if self.index_to_loc == 0:
            start = struct.unpack(">H", d[loca_off + gid * 2:loca_off + gid * 2 + 2])[0] * 2
            end = struct.unpack(">H", d[loca_off + gid * 2 + 2:loca_off + gid * 2 + 4])[0] * 2
        else:
            start = struct.unpack(">I", d[loca_off + gid * 4:loca_off + gid * 4 + 4])[0]
            end = struct.unpack(">I", d[loca_off + gid * 4 + 4:loca_off + gid * 4 + 8])[0]
        glyf_off = self.tables["glyf"][0]
        return glyf_off + start, glyf_off + end

    def advance(self, gid: int) -> int:
        cached = self._adv_cache.get(gid)
        if cached is not None:
            return cached
        d = self.data
        hmtx = self.tables["hmtx"][0]
        if gid < self.num_hmetrics:
            adv = struct.unpack(">H", d[hmtx + gid * 4:hmtx + gid * 4 + 2])[0]
        else:
            last = self.num_hmetrics - 1
            adv = struct.unpack(">H", d[hmtx + last * 4:hmtx + last * 4 + 2])[0]
        self._adv_cache[gid] = adv
        return adv

    def contours(self, gid: int) -> list[list[tuple[float, float, bool]]]:
        cached = self._glyph_cache.get(gid)
        if cached is not None:
            return cached
        contours = self._glyph_contours(gid, 0)
        self._glyph_cache[gid] = contours
        return contours

    def _glyph_contours(self, gid: int, depth: int) -> list[list[tuple[float, float, bool]]]:
        if depth > 8:
            raise _FontError("复合字形嵌套过深")
        d = self.data
        start, end = self._glyph_range(gid)
        if end <= start:
            return []
        p = start
        num_contours = struct.unpack(">h", d[p:p + 2])[0]
        p += 10
        if num_contours >= 0:
            end_pts = list(struct.unpack(">" + "H" * num_contours, d[p:p + 2 * num_contours]))
            p += 2 * num_contours
            instr_len = struct.unpack(">H", d[p:p + 2])[0]
            p += 2 + instr_len
            n_pts = end_pts[-1] + 1 if end_pts else 0
            flags: list[int] = []
            while len(flags) < n_pts:
                f = d[p]
                p += 1
                flags.append(f)
                if f & 0x08:
                    rep = d[p]
                    p += 1
                    flags.extend([f] * rep)
            xs: list[int] = []
            x = 0
            for f in flags:
                if f & 0x02:
                    dx = d[p]
                    p += 1
                    x += dx if (f & 0x10) else -dx
                elif not (f & 0x10):
                    dx = struct.unpack(">h", d[p:p + 2])[0]
                    p += 2
                    x += dx
                xs.append(x)
            ys: list[int] = []
            y = 0
            for f in flags:
                if f & 0x04:
                    dy = d[p]
                    p += 1
                    y += dy if (f & 0x20) else -dy
                elif not (f & 0x20):
                    dy = struct.unpack(">h", d[p:p + 2])[0]
                    p += 2
                    y += dy
                ys.append(y)
            pts = [(float(xs[i]), float(ys[i]), bool(flags[i] & 0x01)) for i in range(n_pts)]
            contours: list[list[tuple[float, float, bool]]] = []
            s = 0
            for e in end_pts:
                contours.append(pts[s:e + 1])
                s = e + 1
            return contours

        contours = []
        while True:
            flags, comp_gid = struct.unpack(">HH", d[p:p + 4])
            p += 4
            if flags & 0x0001:
                a1, a2 = struct.unpack(">hh", d[p:p + 4])
                p += 4
            else:
                a1, a2 = struct.unpack(">bb", d[p:p + 2])
                p += 2
            if not (flags & 0x0002):
                raise _FontError("不支持按点对齐的复合字形")
            dx, dy = float(a1), float(a2)
            a, b, c, dd = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                sc = struct.unpack(">h", d[p:p + 2])[0] / 16384.0
                p += 2
                a = dd = sc
            elif flags & 0x0040:
                sx = struct.unpack(">h", d[p:p + 2])[0] / 16384.0
                sy = struct.unpack(">h", d[p + 2:p + 4])[0] / 16384.0
                p += 4
                a, dd = sx, sy
            elif flags & 0x0080:
                a = struct.unpack(">h", d[p:p + 2])[0] / 16384.0
                b = struct.unpack(">h", d[p + 2:p + 4])[0] / 16384.0
                c = struct.unpack(">h", d[p + 4:p + 6])[0] / 16384.0
                dd = struct.unpack(">h", d[p + 6:p + 8])[0] / 16384.0
                p += 8
            for contour in self._glyph_contours(comp_gid, depth + 1):
                transformed = []
                for gx, gy, on in contour:
                    transformed.append((a * gx + c * gy + dx, b * gx + dd * gy + dy, on))
                contours.append(transformed)
            if not (flags & 0x0020):
                break
        return contours

    def text_width(self, ch: str, size: float) -> float:
        gid = self.gid(ch)
        if not gid:
            return size
        return self.advance(gid) * size / float(self.units_per_em)


_FONT_CACHE: dict[str, _TrueTypeFont] = {}


def _load_font(path: str) -> _TrueTypeFont:
    font = _FONT_CACHE.get(path)
    if font is None:
        font = _TrueTypeFont(path)
        _FONT_CACHE[path] = font
    return font


# ---------------------------------------------------------------- 版式计算 --


PAGE_W = 595.0
PAGE_H = 842.0
MARGIN = 56.0
CONTENT_W = PAGE_W - 2 * MARGIN
PURPLE = (0.42, 0.13, 0.56)
DARK = (0.12, 0.11, 0.15)
GRAY = (0.42, 0.44, 0.50)
LIGHT = (0.78, 0.76, 0.82)
TITLE_TEXT = "大学生创新创业训练计划项目申报书"
FOOTER_TEXT = "广州城市理工学院 · 创新创业学院"


def _wrap_text(text: str, max_width: float, size: float, measure: Callable[[str, float], float]) -> list[str]:
    lines: list[str] = []
    for para in str(text).split("\n"):
        cur = ""
        cur_w = 0.0
        for ch in para:
            w = measure(ch, size)
            if cur and cur_w + w > max_width:
                lines.append(cur)
                cur = ch
                cur_w = w
            else:
                cur += ch
                cur_w += w
        lines.append(cur)
    return lines or [""]


def _layout_project(
    project: dict, measure: Callable[[str, float], float]
) -> tuple[list[tuple[str, float, float, float, tuple[float, float, float]]], list[tuple[float, float, float, float, float, tuple[float, float, float]]]]:
    runs: list[tuple[str, float, float, float, tuple[float, float, float]]] = []
    rules: list[tuple[float, float, float, float, float, tuple[float, float, float]]] = []

    y = 792.0
    runs.append((TITLE_TEXT, 20.0, MARGIN, y, PURPLE))
    rules.append((MARGIN, y - 10, PAGE_W - MARGIN, y - 10, 1.2, PURPLE))
    y -= 40

    fields: list[tuple[str, str]] = [
        ("项目名称：", project["title"]),
        ("项目类别：", project["category"]),
    ]
    if project["batch_name"]:
        fields.append(("申报批次：", project["batch_name"]))
    if project["leader_username"]:
        fields.append(("负责人账号：", project["leader_username"]))
    fields.append(
        ("申请经费：", f"{project['budget_total']:.2f} 元（￥{project['budget_total']:,.2f}）")
    )
    fields.append(("项目状态：", project["status_label"]))
    for label, value in fields:
        for line in _wrap_text(label + value, CONTENT_W, 12.5, measure):
            runs.append((line, 12.5, MARGIN, y, DARK))
            y -= 23

    y -= 6
    rules.append((MARGIN, y, PAGE_W - MARGIN, y, 0.6, LIGHT))
    y -= 30
    runs.append(("项目简介", 14.0, MARGIN, y, PURPLE))
    y -= 24
    for line in _wrap_text(project["summary"], CONTENT_W, 12.0, measure):
        runs.append((line, 12.0, MARGIN, y, DARK))
        y -= 21

    runs.append((FOOTER_TEXT, 9.5, MARGIN, 48.0, GRAY))
    return runs, rules


def _approx_width(ch: str, size: float) -> float:
    if ch == " ":
        return size * 0.5
    return size * (0.55 if ord(ch) < 128 else 1.0)


# ---------------------------------------------------------------- PDF 组装 --


def _fmt(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _pdf_utf16_hex(text: str) -> str:
    return "FEFF" + text.encode("utf-16-be").hex().upper()


def _assemble_pdf(
    objects: list[bytes], info_id: int | None = None, header_info: str = ""
) -> bytes:
    out = bytearray(b"%PDF-1.4\n%" + PDF_MARKER + b"\n")
    if header_info:
        out += b"%" + header_info.replace("\n", " ").encode("utf-8") + b"\n"
    out += b"%\xe2\xe3\xcf\xd3\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii") + b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    trailer = f"<< /Size {len(objects) + 1} /Root 1 0 R".encode("ascii")
    if info_id:
        trailer += f" /Info {info_id} 0 R".encode("ascii")
    trailer += b" >>\n"
    out += b"trailer\n" + trailer
    out += f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    return bytes(out)


def _build_info_object(project: dict) -> bytes:
    producer = _pdf_utf16_hex("大学生创新创业项目管理系统")
    return (
        f"<< /Title <{_pdf_utf16_hex(project['title'])}> "
        f"/Producer <{producer}> /Creator <{producer}> >>"
    ).encode("ascii")


def _glyph_path(contours: list[list[tuple[float, float, bool]]]) -> str:
    ops: list[str] = []

    def quad(cur: tuple[float, float], ctrl: tuple[float, float], end: tuple[float, float]) -> None:
        c1 = (cur[0] + 2.0 / 3.0 * (ctrl[0] - cur[0]), cur[1] + 2.0 / 3.0 * (ctrl[1] - cur[1]))
        c2 = (end[0] + 2.0 / 3.0 * (ctrl[0] - end[0]), end[1] + 2.0 / 3.0 * (ctrl[1] - end[1]))
        ops.append(
            f"{_fmt(c1[0])} {_fmt(c1[1])} {_fmt(c2[0])} {_fmt(c2[1])} "
            f"{_fmt(end[0])} {_fmt(end[1])} c"
        )

    for contour in contours:
        pts = list(contour)
        if not pts:
            continue
        idx = next((i for i, p in enumerate(pts) if p[2]), None)
        if idx is None:
            last, first = pts[-1], pts[0]
            start = ((last[0] + first[0]) / 2.0, (last[1] + first[1]) / 2.0, True)
            pts = [start] + pts
        else:
            pts = pts[idx:] + pts[:idx]
        cur = (pts[0][0], pts[0][1])
        ops.append(f"{_fmt(cur[0])} {_fmt(cur[1])} m")
        i = 1
        n = len(pts)
        while i < n:
            p = pts[i]
            if p[2]:
                cur = (p[0], p[1])
                ops.append(f"{_fmt(cur[0])} {_fmt(cur[1])} l")
                i += 1
            else:
                nxt = pts[(i + 1) % n]
                if nxt[2]:
                    quad(cur, (p[0], p[1]), (nxt[0], nxt[1]))
                    cur = (nxt[0], nxt[1])
                    i += 2
                else:
                    mid = ((p[0] + nxt[0]) / 2.0, (p[1] + nxt[1]) / 2.0)
                    quad(cur, (p[0], p[1]), mid)
                    cur = mid
                    i += 1
        ops.append("h")
    ops.append("f")
    return "\n".join(ops)


def _build_type3_pdf(project: dict, font: _TrueTypeFont) -> bytes:
    runs, rules = _layout_project(project, font.text_width)
    chars: list[str] = []
    seen: set[str] = set()
    for text, _size, _x, _y, _color in runs:
        for ch in text:
            if ch not in seen:
                seen.add(ch)
                chars.append(ch)
    if len(chars) > 255:
        raise _FontError("单页唯一字符数超过 Type3 简单字体上限 255")

    codes = {ch: i + 1 for i, ch in enumerate(chars)}
    glyphs: list[tuple[str, list[list[tuple[float, float, bool]]], int]] = []
    for ch in chars:
        gid = font.gid(ch)
        if not gid:
            raise _FontError(f"字体缺少字形 U+{ord(ch):04X}")
        glyphs.append((ch, font.contours(gid), font.advance(gid)))

    parts = ["q"]
    cur_color: tuple[float, float, float] | None = None
    for text, size, x, y, color in runs:
        if color != cur_color:
            parts.append(f"{_fmt(color[0])} {_fmt(color[1])} {_fmt(color[2])} rg")
            cur_color = color
        data = "".join(f"{codes[ch]:02X}" for ch in text)
        parts.append(f"BT /F1 {_fmt(size)} Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm <{data}> Tj ET")
    for x1, y1, x2, y2, width, color in rules:
        parts.append(
            f"{_fmt(color[0])} {_fmt(color[1])} {_fmt(color[2])} RG "
            f"{_fmt(width)} w {_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S"
        )
    parts.append("Q")
    content = ("\n".join(parts) + "\n").encode("ascii")

    bf = [f"<{codes[ch]:02X}> <{ch.encode('utf-16-be').hex().upper()}>" for ch in chars]
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<00> <FF>",
        "endcodespacerange",
    ]
    for i in range(0, len(bf), 100):
        chunk = bf[i:i + 100]
        cmap_lines.append(f"{len(chunk)} beginbfchar")
        cmap_lines.extend(chunk)
        cmap_lines.append("endbfchar")
    cmap_lines.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
    cmap_bytes = ("\n".join(cmap_lines) + "\n").encode("ascii")

    n = len(glyphs)
    info_id = 7 + n
    font_matrix = 1.0 / float(font.units_per_em)
    bbox = font.bbox
    char_procs = " ".join(f"/g{i + 1} {7 + i} 0 R" for i in range(n))
    differences = " ".join(f"/g{i + 1}" for i in range(n))
    widths = " ".join(str(adv) for _ch, _contours, adv in glyphs)

    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
    )
    objects.append(
        (
            f"<< /Type /Font /Subtype /Type3 /Name /F1 "
            f"/FontBBox [{bbox[0]} {bbox[1]} {bbox[2]} {bbox[3]}] "
            f"/FontMatrix [{font_matrix:.10f} 0 0 {font_matrix:.10f} 0 0] "
            f"/CharProcs << {char_procs} >> "
            f"/Encoding << /Type /Encoding /Differences [1 {differences}] >> "
            f"/FirstChar 1 /LastChar {n} /Widths [{widths}] "
            f"/Resources << >> /ToUnicode 6 0 R >>"
        ).encode("ascii")
    )
    objects.append(f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"endstream")
    objects.append(f"<< /Length {len(cmap_bytes)} >>\nstream\n".encode("ascii") + cmap_bytes + b"endstream")
    for _ch, contours, adv in glyphs:
        stream = (f"{adv} 0 d0\n" + _glyph_path(contours) + "\n").encode("ascii")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream")
    objects.append(_build_info_object(project))
    header_info = f"BUDGET={project['budget_total']:.2f} TITLE={project['title']}"
    return _assemble_pdf(objects, info_id=info_id, header_info=header_info)


def _build_cid_pdf(project: dict) -> bytes:
    """字体不可用时的离线兜底：标准中文 CID 字体 STSong-Light（不嵌入）。"""
    runs, rules = _layout_project(project, _approx_width)
    parts = ["q"]
    cur_color: tuple[float, float, float] | None = None
    for text, size, x, y, color in runs:
        if color != cur_color:
            parts.append(f"{_fmt(color[0])} {_fmt(color[1])} {_fmt(color[2])} rg")
            cur_color = color
        data = text.encode("utf-16-be").hex().upper()
        parts.append(f"BT /F1 {_fmt(size)} Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm <{data}> Tj ET")
    for x1, y1, x2, y2, width, color in rules:
        parts.append(
            f"{_fmt(color[0])} {_fmt(color[1])} {_fmt(color[2])} RG "
            f"{_fmt(width)} w {_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S"
        )
    parts.append("Q")
    content = ("\n".join(parts) + "\n").encode("ascii")

    units: list[bytes] = []
    seen_units: set[bytes] = set()
    for text, _size, _x, _y, _color in runs:
        raw = text.encode("utf-16-be")
        for i in range(0, len(raw), 2):
            unit = raw[i:i + 2]
            if unit not in seen_units:
                seen_units.add(unit)
                units.append(unit)
    bf = [f"<{unit.hex().upper()}> <{unit.hex().upper()}>" for unit in units]
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    for i in range(0, len(bf), 100):
        chunk = bf[i:i + 100]
        cmap_lines.append(f"{len(chunk)} beginbfchar")
        cmap_lines.extend(chunk)
        cmap_lines.append("endbfchar")
    cmap_lines.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
    cmap_bytes = ("\n".join(cmap_lines) + "\n").encode("ascii")

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts [7 0 R] /ToUnicode 6 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"endstream",
        f"<< /Length {len(cmap_bytes)} >>\nstream\n".encode("ascii") + cmap_bytes + b"endstream",
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> "
        b"/FontDescriptor 8 0 R /DW 1000 >>",
        b"<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 "
        b"/FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 /Descent -120 "
        b"/CapHeight 880 /StemV 93 >>",
        _build_info_object(project),
    ]
    header_info = f"BUDGET={project['budget_total']:.2f} TITLE={project['title']}"
    return _assemble_pdf(objects, info_id=9, header_info=header_info)


def build_demo_pdf(project: dict) -> bytes:
    """根据项目记录生成单页中文演示申报书 PDF 字节。"""
    norm = _normalize_project(project)
    for path in _font_candidates():
        try:
            font = _load_font(path)
            return _build_type3_pdf(norm, font)
        except Exception:
            continue
    return _build_cid_pdf(norm)
