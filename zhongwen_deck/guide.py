"""Generator for the trilingual (Japanese + Chinese + Korean) immersion roadmap.

The poster is a standalone, self-contained SVG (illustrations from Irasutoya are
embedded as base64 PNG) plus an optional PNG raster (via ``resvg_py``).

Layout is deterministic: every block is placed with absolute coordinates, text
is measured with the system Segoe UI / Noto Sans fonts and wrapped manually so
that the vector and raster versions look identical without a browser.

Entry point: :func:`build_guide`.  Run ``python scripts/build_guide.py --help``.
"""

from __future__ import annotations

import base64
import html
import io
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from PIL import Image, ImageFont

from . import images as deck_images
from .core import ROOT

GUIDE_DIR = ROOT / "guides"
GUIDE_SVG = GUIDE_DIR / "trilingual-roadmap.svg"
GUIDE_PNG = GUIDE_DIR / "trilingual-roadmap.png"
GUIDE_IMAGES_MANIFEST = ROOT / "data" / "guide_images.json"

FONT_FAMILY = (
    # Noto Sans KR covers Cyrillic, Latin, kana, hanzi and hangul, so resvg never
    # needs per-glyph fallback (which would distort advances in mixed-script runs).
    "'Noto Sans KR', 'Noto Sans JP', 'Noto Sans SC', 'Segoe UI', 'Noto Sans', "
    "'Microsoft YaHei', 'Malgun Gothic', 'Yu Gothic', Arial, sans-serif"
)

_FONT_DIRS = [
    Path(r"C:\Windows\Fonts"),
    Path("/usr/share/fonts/truetype"),
    Path("/System/Library/Fonts"),
]

# role -> weight class ("regular" | "bold") -> candidate file names
_FONT_CANDIDATES: dict[tuple[str, str], list[str]] = {
    ("ui", "regular"): ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"],
    ("ui", "bold"): ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
    ("sc", "regular"): ["NotoSansSC-VF.ttf", "msyh.ttc", "simsun.ttc"],
    ("sc", "bold"): ["NotoSansSC-VF.ttf", "msyhbd.ttc", "msyh.ttc", "simsun.ttc"],
    ("jp", "regular"): ["NotoSansJP-VF.ttf", "YuGothR.ttc", "meiryo.ttc"],
    ("jp", "bold"): ["NotoSansJP-VF.ttf", "YuGothB.ttc", "meiryo.ttc"],
    ("kr", "regular"): ["NotoSansKR-VF.ttf", "malgun.ttf"],
    ("kr", "bold"): ["NotoSansKR-VF.ttf", "malgunbd.ttf", "malgun.ttf"],
}


def _resolve_font(role: str, weight: int) -> Path | None:
    wclass = "bold" if weight >= 600 else "regular"
    names = _FONT_CANDIDATES[(role, wclass)]
    # look in known dirs (also walk one level down for linux layouts)
    for d in _FONT_DIRS:
        if not d.exists():
            continue
        for name in names:
            p = d / name
            if p.exists():
                return p
        for name in names:
            for p in d.rglob(name):
                return p
    return None


@lru_cache(maxsize=512)
def _pil_font(role: str, weight: int, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _resolve_font(role, weight)
    if path is not None:
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    # last resort: PIL default (always available, scalable in recent Pillow)
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


_CJK_RANGES = (
    (0x2E80, 0x303F),  # CJK punctuation
    (0x3040, 0x30FF),  # kana
    (0x31F0, 0x31FF),
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),  # unified ideographs
    (0xF900, 0xFAFF),
    (0xFF00, 0xFFEF),  # fullwidth forms
)
_HANGUL_RANGES = (
    (0x1100, 0x11FF),
    (0x3130, 0x318F),
    (0xAC00, 0xD7AF),
)


def _char_role(ch: str) -> str:
    cp = ord(ch)
    for lo, hi in _HANGUL_RANGES:
        if lo <= cp <= hi:
            return "kr"
    if 0x3040 <= cp <= 0x30FF or 0x31F0 <= cp <= 0x31FF:
        return "jp"
    for lo, hi in _CJK_RANGES:
        if lo <= cp <= hi:
            return "sc"
    return "ui"


@lru_cache(maxsize=200_000)
def _char_width(ch: str, size: int, weight: int) -> float:
    role = _char_role(ch)
    font = _pil_font(role, weight, size)
    try:
        return float(font.getlength(ch))
    except Exception:
        return float(size)


def text_width(text: str, size: float, weight: int = 400) -> float:
    isize = max(1, int(round(size)))
    return sum(_char_width(ch, isize, weight) for ch in text)


_TOKEN_SPLIT_RE = re.compile(r"[\u2E80-\u9FFF\uAC00-\uD7AF\u3040-\u30FF]|[^\s\u2E80-\u9FFF\uAC00-\uD7AF\u3040-\u30FF]+|\s+")


def _tokens(text: str) -> list[str]:
    raw = _TOKEN_SPLIT_RE.findall(text)
    out: list[str] = []
    for tok in raw:
        if len(tok) > 1 and not tok.isspace() and any(c in tok for c in "/→"):
            # allow breaks after slash / arrow inside long tokens
            buf = ""
            for ch in tok:
                buf += ch
                if ch in "/→":
                    out.append(buf)
                    buf = ""
            if buf:
                out.append(buf)
        else:
            out.append(tok)
    return out


def wrap_text(text: str, max_width: float, size: float, weight: int = 400) -> list[str]:
    """Greedy word wrap that also handles long words and CJK characters."""
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        if paragraph == "":
            lines.append("")
            continue
        cur = ""
        cur_w = 0.0
        for tok in _tokens(paragraph):
            if tok.isspace():
                if cur:
                    cur += " "
                    cur_w += text_width(" ", size, weight)
                continue
            tok_w = text_width(tok, size, weight)
            if cur_w + tok_w <= max_width + 0.01:
                cur += tok
                cur_w += tok_w
                continue
            if cur.strip():
                lines.append(cur.rstrip())
                cur, cur_w = "", 0.0
            if tok_w <= max_width:
                cur, cur_w = tok, tok_w
                continue
            # hard split a too-long token char by char
            part = ""
            part_w = 0.0
            for ch in tok:
                cw = text_width(ch, size, weight)
                if part_w + cw > max_width and part:
                    lines.append(part)
                    part, part_w = "", 0.0
                part += ch
                part_w += cw
            cur, cur_w = part, part_w
        lines.append(cur.rstrip())
    # drop leading/trailing empty lines but keep intentional blank lines inside
    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return lines or [""]


def esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.1f}"


def _line_height(size: float) -> float:
    return round(size * 1.3, 1)


def _block_height(lines: int, size: float) -> float:
    if lines <= 0:
        return 0.0
    return (lines - 1) * _line_height(size) + round(size * 1.22, 1)


def _baseline_offset(size: float) -> float:
    return round(size * 0.98, 1)


# ---------------------------------------------------------------------------
# SVG helpers


class Doc:
    def __init__(self) -> None:
        self.body: list[str] = []
        self.bg: list[str] = []
        self.defs: list[str] = []
        self.nodes: dict[str, tuple[float, float, float, float]] = {}
        self._clip_id = 0

    def add(self, s: str) -> None:
        self.body.append(s)

    def node(self, nid: str, x: float, y: float, w: float, h: float) -> None:
        self.nodes[nid] = (x, y, w, h)


def rect(x: float, y: float, w: float, h: float, *, fill: str, stroke: str | None = None,
         rx: float = 0, sw: float = 1.0, opacity: float | None = None, dash: str | None = None) -> str:
    attrs = [f'x="{_fmt(x)}"', f'y="{_fmt(y)}"', f'width="{_fmt(w)}"', f'height="{_fmt(h)}"', f'fill="{fill}"']
    if rx:
        attrs.append(f'rx="{_fmt(rx)}"')
    if stroke:
        attrs.append(f'stroke="{stroke}"')
        attrs.append(f'stroke-width="{_fmt(sw)}"')
    if opacity is not None:
        attrs.append(f'opacity="{_fmt(opacity)}"')
    if dash:
        attrs.append(f'stroke-dasharray="{dash}"')
    return "<rect " + " ".join(attrs) + "/>"


def text_el(x: float, top: float, lines: list[str], *, size: float, weight: int, fill: str,
            anchor: str = "start", lh: float | None = None, italic: bool = False,
            letter_spacing: float | None = None, opacity: float | None = None) -> str:
    if not lines:
        return ""
    lh = lh or _line_height(size)
    base0 = top + _baseline_offset(size)
    attrs = [
        f'x="{_fmt(x)}"', f'y="{_fmt(base0)}"', f'font-family="{FONT_FAMILY}"',
        f'font-size="{_fmt(size)}"', f'font-weight="{weight}"', f'fill="{fill}"',
        f'text-anchor="{anchor}"',
    ]
    if italic:
        attrs.append('font-style="italic"')
    if letter_spacing is not None:
        attrs.append(f'letter-spacing="{_fmt(letter_spacing)}"')
    if opacity is not None:
        attrs.append(f'opacity="{_fmt(opacity)}"')
    parts = [f"<text {' '.join(attrs)}>"]
    for i, line in enumerate(lines):
        dy = 0 if i == 0 else _fmt(lh)
        parts.append(f'<tspan x="{_fmt(x)}" dy="{_fmt(dy) if isinstance(dy, float) else dy}">{esc(line)}</tspan>')
    parts.append("</text>")
    return "".join(parts)


def arrow_down(doc: Doc, cx: float, y1: float, y2: float, color: str, *, sw: float = 1.4,
               dashed: bool = False) -> None:
    """Vertical arrow pointing down from y1 to y2 (triangle at y2)."""
    dash = ' stroke-dasharray="4 3"' if dashed else ""
    doc.add(
        f'<line x1="{_fmt(cx)}" y1="{_fmt(y1)}" x2="{_fmt(cx)}" y2="{_fmt(y2 - 6)}" '
        f'stroke="{color}" stroke-width="{_fmt(sw)}"{dash}/>'
    )
    doc.add(
        f'<polygon points="{_fmt(cx - 4.2)},{_fmt(y2 - 7)} {_fmt(cx + 4.2)},{_fmt(y2 - 7)} {_fmt(cx)},{_fmt(y2)}" '
        f'fill="{color}"/>'
    )


def arrow_header(doc: Doc, x1: float, y1: float, x2: float, y2: float, color: str, *, sw: float = 1.4,
                 dashed: bool = False) -> None:
    """Straight arrow from (x1,y1) to (x2,y2) with a small triangle head."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    # base of head
    bx, by = x2 - ux * 7, y2 - uy * 7
    dash = ' stroke-dasharray="4 3"' if dashed else ""
    doc.add(f'<line x1="{_fmt(x1)}" y1="{_fmt(y1)}" x2="{_fmt(bx)}" y2="{_fmt(by)}" stroke="{color}" stroke-width="{_fmt(sw)}"{dash}/>')
    px, py = -uy, ux
    doc.add(
        f'<polygon points="{_fmt(x2)},{_fmt(y2)} {_fmt(bx + px * 4.2)},{_fmt(by + py * 4.2)} '
        f'{_fmt(bx - px * 4.2)},{_fmt(by - py * 4.2)}" fill="{color}"/>'
    )


def polyline_arrow(doc: Doc, points: list[tuple[float, float]], color: str, *, sw: float = 1.4,
                   dashed: bool = False) -> None:
    """Orthogonal-ish polyline ending with an arrowhead on the last segment."""
    if len(points) < 2:
        return
    (x1, y1), (x2, y2) = points[-2], points[-1]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    bx, by = x2 - ux * 7, y2 - uy * 7
    pts = points[:-1] + [(bx, by)]
    d = "M " + " L ".join(f"{_fmt(px)} {_fmt(py)}" for px, py in pts)
    dash = ' stroke-dasharray="4 3"' if dashed else ""
    doc.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{_fmt(sw)}"{dash} stroke-linejoin="round"/>')
    px, py = -uy, ux
    doc.add(
        f'<polygon points="{_fmt(x2)},{_fmt(y2)} {_fmt(bx + px * 4.2)},{_fmt(by + py * 4.2)} '
        f'{_fmt(bx - px * 4.2)},{_fmt(by - py * 4.2)}" fill="{color}"/>'
    )


# ---------------------------------------------------------------------------
# Block rendering


DEFAULT_THEME: dict[str, str] = {
    "fill": "#f3f3f7",
    "stroke": "#c9c9d6",
    "title": "#3d3556",
    "text": "#2c2638",
    "muted": "#6a6380",
    "pill_fill": "#ffffff",
    "pill_stroke": "#d3d0e0",
    "dark_fill": "#4a2d7a",
    "dark_text": "#ffffff",
    "accent": "#6b4a9c",
}


def _merge(theme: dict[str, str], opts: dict[str, Any] | None) -> dict[str, str]:
    out = dict(DEFAULT_THEME)
    out.update(theme)
    if opts:
        for k in ("fill", "stroke", "title", "text", "pill_fill", "pill_stroke", "dark_fill",
                  "dark_text", "accent", "muted"):
            if k in opts and opts[k] is not None:
                out[k] = opts[k]
    return out


def render_box(
    doc: Doc,
    x: float,
    y: float,
    w: float,
    text: str,
    theme: dict[str, str],
    *,
    variant: str = "box",
    size: float = 13.3,
    weight: int | None = None,
    align: str = "center",
    pad_x: float = 11,
    pad_y: float = 8.5,
    gap: float = 9,
    rx: float = 8,
    id: str | None = None,
    dash: bool = False,
    fill: str | None = None,
    stroke: str | None = None,
    color: str | None = None,
    left_bar: str | None = None,
    letter_spacing: float | None = None,
    upper: bool = False,
    width_override: float | None = None,
) -> float:
    """Draw a rounded box with wrapped text. Returns y after the block (incl. gap)."""
    t = theme
    if variant == "dark":
        fill = fill or t["dark_fill"]
        stroke = stroke or fill
        color = color or t["dark_text"]
        weight = weight or 700
    elif variant == "pill":
        fill = fill or t["pill_fill"]
        stroke = stroke or t["pill_stroke"]
        color = color or t["text"]
        weight = weight or 500
        rx = rx if rx != 8 else 13
        pad_x = pad_x if pad_x != 11 else 14
        pad_y = pad_y if pad_y != 8.5 else 6
        gap = gap if gap != 9 else 6
    elif variant == "warn":
        fill = fill or "#fff1ef"
        stroke = stroke or "#d0675a"
        color = color or "#7a2b22"
        dash = True
        weight = weight or 500
    elif variant == "note":
        fill = fill or "none"
        stroke = stroke or None
        color = color or t["muted"]
    elif variant == "accent":
        fill = fill or t["pill_fill"]
        stroke = stroke or t["stroke"]
        color = color or t["text"]
    else:
        fill = fill or t["fill"]
        stroke = stroke or t["stroke"]
        color = color or t["text"]
    weight = weight or 500
    if upper:
        text = text.upper()
    bx = x
    bw = width_override if width_override is not None else w
    inner_w = bw - 2 * pad_x
    lines = wrap_text(text, inner_w, size, weight)
    th = _block_height(len(lines), size)
    h = th + 2 * pad_y
    if variant == "note":
        # plain text block (no rectangle)
        tx = bx + (bw / 2 if align == "center" else pad_x * 0.4)
        anchor = "middle" if align == "center" else "start"
        doc.add(text_el(tx, y + pad_y - 4, lines, size=size, weight=weight, fill=color, anchor=anchor,
                        letter_spacing=letter_spacing))
    else:
        doc.add(rect(bx, y, bw, h, fill=fill, stroke=stroke, rx=rx,
                     sw=1.15 if stroke else 0, dash="5 3" if dash else None))
        if left_bar:
            doc.add(rect(bx + 5, y + 6, 4, h - 12, fill=left_bar, rx=2))
        tx = bx + bw / 2 if align == "center" else bx + pad_x + (6 if left_bar else 0)
        anchor = "middle" if align == "center" else "start"
        doc.add(text_el(tx, y + pad_y, lines, size=size, weight=weight, fill=color, anchor=anchor,
                        letter_spacing=letter_spacing))
    if id:
        doc.node(id, bx, y, bw, h)
    return y + h + gap


def _layout_pills(items: list[str], width: float, size: float, weight: int, pad_x: float,
                  gap_x: float, gap_y: float) -> tuple[list[list[tuple[str, float]]], float, float]:
    """Pack pills into rows. Returns (rows, pill_height, total_height)."""
    pill_h = round(size * 1.3 + 9, 1)
    rows: list[list[tuple[str, float]]] = []
    cur: list[tuple[str, float]] = []
    cur_w = 0.0
    for item in items:
        text = str(item)
        tw = text_width(text, size, weight)
        pw = min(tw + 2 * pad_x, width)
        if cur and cur_w + pw > width + 0.01:
            rows.append(cur)
            cur, cur_w = [], 0.0
        cur.append((text, pw + 1.0))
        cur_w += pw + gap_x
    if cur:
        rows.append(cur)
    total = len(rows) * pill_h + max(len(rows) - 1, 0) * gap_y
    return rows, pill_h, total


def _draw_pills(doc: Doc, x: float, y: float, width: float, items: list[str], theme: dict[str, str],
                *, size: float = 12.4, weight: int = 500, pad_x: float = 9, gap_x: float = 6,
                gap_y: float = 6, fill: str | None = None, stroke: str | None = None,
                color: str | None = None, rx: float = 9, min_w: float = 0) -> float:
    fill = fill or theme["pill_fill"]
    stroke = stroke or theme["pill_stroke"]
    color = color or theme["text"]
    rows, pill_h, total = _layout_pills(items, width, size, weight, pad_x, gap_x, gap_y)
    cy = y
    for row in rows:
        cx = x
        for text, pw in row:
            pw_draw = min(pw, width)
            doc.add(rect(cx, cy, pw_draw, pill_h, fill=fill, stroke=stroke, rx=rx, sw=1.0))
            lines = wrap_text(text, max(pw_draw - 2 * pad_x, 10), size, weight)
            if len(lines) == 1:
                anchor_x = cx + pw_draw / 2
                top = cy + (pill_h - round(size * 1.22, 1)) / 2
                doc.add(text_el(anchor_x, top, lines, size=size, weight=weight, fill=color, anchor="middle"))
            else:
                th = _block_height(len(lines), size)
                top = cy + (pill_h - th) / 2
                doc.add(text_el(cx + pad_x, top, lines, size=size, weight=weight, fill=color, anchor="start"))
            cx += pw + gap_x
        cy += pill_h + gap_y
    return y + total


def _group_render(doc: Doc, x: float, y: float, w: float, spec: dict[str, Any], theme: dict[str, str],
                  *, gap: float = 10, pad_x: float = 10, pad_y: float = 10) -> float:
    t = theme
    fill = spec.get("fill") or t["fill"]
    stroke = spec.get("stroke") or t["stroke"]
    title = spec.get("title")
    sub = spec.get("sub")
    items = spec.get("items") or []
    variant = spec.get("variant", "pills")
    inner_w = w - 2 * pad_x
    # render children into a scratch doc
    tmp = Doc()
    cy = y + pad_y
    if title:
        title_size = spec.get("title_size", 13.2)
        title_weight = spec.get("title_weight", 700)
        tl = wrap_text(title, inner_w, title_size, title_weight)
        tmp.add(text_el(x + w / 2, cy, tl, size=title_size, weight=title_weight, fill=t["title"], anchor="middle"))
        cy += _block_height(len(tl), title_size) + (5 if items else 0)
    if sub:
        sl = wrap_text(sub, inner_w, 11.6, 400)
        tmp.add(text_el(x + w / 2, cy, sl, size=11.6, weight=400, fill=t["muted"], anchor="middle"))
        cy += _block_height(len(sl), 11.6) + 5
    if items:
        if variant == "pills":
            cy = _draw_pills(tmp, x + pad_x, cy, inner_w, items, t,
                             size=spec.get("item_size", 12.4), fill=spec.get("pill_fill"),
                             stroke=spec.get("pill_stroke"))
        elif variant == "list":
            for item in items:
                cy = render_box(tmp, x + pad_x, cy, inner_w, item, t, size=spec.get("item_size", 12.8),
                                align="left", pad_x=9, pad_y=6.5, gap=5, rx=7, weight=500,
                                fill=spec.get("pill_fill"), stroke=spec.get("pill_stroke"))
            cy -= 5
        elif variant == "text":
            isz = spec.get("item_size", 12.8)
            for item in items:
                lines = wrap_text(item, inner_w, isz, 400)
                tmp.add(text_el(x + pad_x, cy, lines, size=isz, weight=400, fill=t["text"], anchor="start"))
                cy += _block_height(len(lines), isz) + 4
        elif variant == "steps":
            isz = spec.get("item_size", 12.2)
            num_r = round(isz * 0.72, 1)
            num_w = num_r * 2 + 8
            text_w = inner_w - num_w
            accent = spec.get("accent") or t["accent"]
            for i, item in enumerate(items, 1):
                lines = wrap_text(item, text_w, isz, 500)
                th = _block_height(len(lines), isz)
                ccx = x + pad_x + num_r
                ccy = cy + round(isz * 0.58, 1)
                tmp.add(f'<circle cx="{_fmt(ccx)}" cy="{_fmt(ccy)}" r="{_fmt(num_r)}" '
                        f'fill="{_lighten(accent, 0.84)}" stroke="{accent}" stroke-width="1"/>')
                tmp.add(text_el(ccx, ccy - round(isz * 0.58, 1) + 1.2, [str(i)], size=isz - 1.2,
                                weight=700, fill=accent, anchor="middle"))
                tmp.add(text_el(x + pad_x + num_w, cy, lines, size=isz, weight=500,
                                fill=spec.get("color") or t["text"], anchor="start"))
                cy += th + 7
                if i < len(items):
                    tmp.add(f'<line x1="{_fmt(x + pad_x + num_w)}" y1="{_fmt(cy - 3.5)}" '
                            f'x2="{_fmt(x + w - pad_x)}" y2="{_fmt(cy - 3.5)}" '
                            f'stroke="{_lighten(accent, 0.82)}" stroke-width="1" stroke-dasharray="2 3"/>')
            cy -= 7
        elif variant == "kv":
            isz = spec.get("item_size", 11.8)
            term_w = spec.get("term_w") or min(108.0, inner_w * 0.34)
            accent = spec.get("accent") or t["accent"]
            for i, row in enumerate(items):
                term, desc = row if isinstance(row, (tuple, list)) else (row, "")
                tl = wrap_text(term, term_w - 7, isz, 700)
                dl = wrap_text(desc, inner_w - term_w, isz - 0.4, 400)
                th = max(_block_height(len(tl), isz), _block_height(len(dl), isz - 0.4))
                tmp.add(text_el(x + pad_x, cy, tl, size=isz, weight=700,
                                fill=spec.get("term_color") or t["title"], anchor="start"))
                tmp.add(text_el(x + pad_x + term_w, cy, dl, size=isz - 0.4, weight=400,
                                fill=spec.get("color") or t["text"], anchor="start"))
                cy += th + 6
                if i < len(items) - 1:
                    tmp.add(f'<line x1="{_fmt(x + pad_x)}" y1="{_fmt(cy - 3)}" '
                            f'x2="{_fmt(x + w - pad_x)}" y2="{_fmt(cy - 3)}" '
                            f'stroke="{_lighten(accent, 0.84)}" stroke-width="1" stroke-dasharray="2 3"/>')
            cy -= 6
    h = cy - y + pad_y
    doc.add(rect(x, y, w, h, fill=fill, stroke=stroke, rx=10, sw=1.15,
                 dash="5 3" if spec.get("dash") else None))
    doc.body.extend(tmp.body)
    if spec.get("id"):
        doc.node(spec["id"], x, y, w, h)
    return y + h + gap


def render_table(doc: Doc, x: float, y: float, w: float, headers: list[Any], rows: list[list[Any]],
                 theme: dict[str, str], *, widths: list[float] | None = None, size: float = 10.8,
                 gap: float = 10, pad_x: float = 5, pad_y: float = 4.5,
                 header_fill: str | None = None, row_fill: str | None = None,
                 alt_fill: str | None = None, stroke: str | None = None) -> float:
    """Draw a small grid table with wrapped cells. Returns y after the table."""
    t = theme
    n = max(len(headers), 1)
    widths = widths or [1] * n
    total = sum(widths) or 1.0
    col_ws = [w * wt / total for wt in widths]
    hfill = header_fill or _lighten(t["accent"], 0.78)
    rfill = row_fill or "#ffffff"
    afill = alt_fill or _lighten(t["accent"], 0.93)
    bstroke = stroke or _lighten(t["accent"], 0.55)
    hcolor = _darken(t["accent"], 0.35)

    def cell_height(text: Any, cw: float, sz: float, weight: int) -> tuple[list[str], float]:
        lines = wrap_text(str(text), max(cw - 2 * pad_x, 8), sz, weight)
        return lines, _block_height(len(lines), sz) + 2 * pad_y

    hlines = [cell_height(h, cw, size, 700) for h, cw in zip(headers, col_ws)]
    hh = max(lh for _, lh in hlines)
    row_hs = []
    row_lines = []
    for row in rows:
        cells = [cell_height(c, cw, size, 500) for c, cw in zip(row, col_ws)]
        row_lines.append([cl for cl, _ in cells])
        row_hs.append(max(lh for _, lh in cells))
    total_h = hh + sum(row_hs)
    doc.add(rect(x, y, w, total_h, fill=rfill, stroke=bstroke, rx=5, sw=1.0))
    doc.add(rect(x, y, w, hh, fill=hfill, stroke=bstroke, rx=5, sw=1.0))
    cy = y
    for i, (lines, lh) in enumerate(hlines):
        cx = x + sum(col_ws[:i])
        doc.add(text_el(cx + pad_x, cy + pad_y, lines, size=size, weight=700, fill=hcolor, anchor="start"))
    cy += hh
    for ri, row in enumerate(row_lines):
        if ri % 2 == 1:
            doc.add(rect(x, cy, w, row_hs[ri], fill=afill))
        for ci, lines in enumerate(row):
            cx = x + sum(col_ws[:ci])
            doc.add(text_el(cx + pad_x, cy + pad_y, lines, size=size, weight=500,
                            fill=t["text"], anchor="start"))
        cy += row_hs[ri]
    # grid lines
    for i in range(1, len(col_ws)):
        lx = x + sum(col_ws[:i])
        doc.add(f'<line x1="{_fmt(lx)}" y1="{_fmt(y)}" x2="{_fmt(lx)}" y2="{_fmt(y + total_h)}" '
                f'stroke="{bstroke}" stroke-width="0.8"/>')
    yy = y + hh
    for rh in row_hs[:-1]:
        yy += rh
        doc.add(f'<line x1="{_fmt(x)}" y1="{_fmt(yy)}" x2="{_fmt(x + w)}" y2="{_fmt(yy)}" '
                f'stroke="{bstroke}" stroke-width="0.8"/>')
    return y + total_h + gap


def render_flow(doc: Doc, x: float, y: float, w: float, steps: list[str], theme: dict[str, str],
                *, gap: float = 10, loop: bool = False, size: float = 12.9, align: str = "center",
                variant: str = "box", fill: str | None = None, stroke: str | None = None,
                arrow_color: str | None = None) -> float:
    """Vertical chain of boxes with arrows; optional return arrow (loop)."""
    color_arrow = arrow_color or theme["accent"]
    reserve = 0.0
    bx = x
    bw = w
    if loop:
        reserve = 24.0
        bx = x + reserve
        bw = w - reserve
    cy = y
    rects: list[tuple[float, float, float, float]] = []
    for i, step in enumerate(steps):
        cy = render_box(doc, bx, cy, bw, step, theme, size=size, align=align, pad_y=7.5, gap=0,
                        variant=variant, fill=fill, stroke=stroke, weight=500)
        lines = wrap_text(step, bw - 22, size, 500)
        last_h = _block_height(len(lines), size) + 17
        rects.append((bx, cy - last_h, bw, last_h))
        if i < len(steps) - 1:
            arrow_down(doc, bx + bw / 2, cy + 1, cy + 15, color_arrow, sw=1.35)
            cy += 16
    end_y = rects[-1][1] + rects[-1][3]
    if loop and rects:
        fx, fy, fw, fh = rects[0]
        lx, ly, lw, lh = rects[-1]
        right = bx + bw + 7
        mid_from = ly + lh / 2
        mid_to = fy + fh / 2
        polyline_arrow(doc, [(bx + bw, mid_from), (right, mid_from), (right, mid_to), (bx + bw + 0.5, mid_to)],
                       color_arrow, sw=1.35)
    return end_y + gap


def render_donut(doc: Doc, cx: float, y: float, radius: float, segments: list[tuple[str, float, str]],
                 theme: dict[str, str], *, center: str | None = None, center_sub: str | None = None,
                 legend: bool = True, width: float | None = None) -> float:
    total = sum(max(v, 0) for _, v, _ in segments) or 1.0
    ring = max(14.0, radius * 0.30)
    r_out = radius
    r_in = radius - ring
    cy = y + radius
    angle = -90.0
    for label, value, color in segments:
        if value <= 0:
            continue
        sweep = value / total * 360.0
        a0 = math.radians(angle)
        a1 = math.radians(angle + sweep)
        # avoid full-circle degenerate
        if sweep >= 359.99:
            sweep = 359.99
            a1 = math.radians(angle + sweep)
        large = 1 if sweep > 180 else 0
        x0o, y0o = cx + r_out * math.cos(a0), cy + r_out * math.sin(a0)
        x1o, y1o = cx + r_out * math.cos(a1), cy + r_out * math.sin(a1)
        x0i, y0i = cx + r_in * math.cos(a0), cy + r_in * math.sin(a0)
        x1i, y1i = cx + r_in * math.cos(a1), cy + r_in * math.sin(a1)
        d = (
            f"M {_fmt(x0o)} {_fmt(y0o)} A {_fmt(r_out)} {_fmt(r_out)} 0 {large} 1 {_fmt(x1o)} {_fmt(y1o)} "
            f"L {_fmt(x1i)} {_fmt(y1i)} A {_fmt(r_in)} {_fmt(r_in)} 0 {large} 0 {_fmt(x0i)} {_fmt(y0i)} Z"
        )
        doc.add(f'<path d="{d}" fill="{color}" stroke="#ffffff" stroke-width="1.6"/>')
        angle += sweep
    if center:
        lines = center.split("\n")
        size = 17 if len(lines) == 1 else 15
        th = _block_height(len(lines), size)
        doc.add(text_el(cx, cy - th / 2 - (6 if center_sub else 0), lines, size=size, weight=700,
                        fill=theme["title"], anchor="middle"))
    if center_sub:
        doc.add(text_el(cx, cy + 2, [center_sub], size=10.5, weight=600, fill=theme["muted"], anchor="middle"))
    bottom = y + 2 * radius
    if legend:
        lx = cx - radius
        ly = bottom + 7
        # one legend line per 2 entries or full width; keep simple: wrap manually into lines
        entries = [(lab, val, col) for lab, val, col in segments]
        line = ""
        cur = lx
        for lab, val, col in entries:
            txt = f"{lab} {round(val / total * 100)}%"
            tw = text_width(txt, 11.2, 600)
            entry_w = tw + 14
            if cur > lx and cur + entry_w > lx + 2 * radius:
                cy2 = ly + 15
                ly = cy2 - 15
                ly += 15
                cur = lx
            doc.add(f'<circle cx="{_fmt(cur + 4)}" cy="{_fmt(ly + 7.5)}" r="3.6" fill="{col}"/>')
            doc.add(text_el(cur + 11, ly, [txt], size=11.2, weight=600, fill=theme["text"], anchor="start"))
            cur += entry_w + 4
        bottom = ly + 16
    return bottom


def embed_image(doc: Doc, x: float, y: float, w: float, *, src: Path, img_h: float | None = None,
                align: str = "center", max_w: float | None = None, radius: float = 0) -> float:
    """Embed an image (PNG) as base64, scaled to height (or width), returned bottom y."""
    im = Image.open(src)
    iw, ih = im.size
    if img_h is not None:
        dw = img_h * iw / ih
        dh = img_h
    else:
        dw = w
        dh = dw * ih / iw
    limit = max_w if max_w is not None else w
    if dw > limit:
        scale = limit / dw
        dw *= scale
        dh *= scale
    if align == "center":
        dx = x + (w - dw) / 2
    elif align == "right":
        dx = x + w - dw
    else:
        dx = x
    # downscale to keep the SVG compact (2x the display size, capped)
    target = min(max(int(round(dh * 2.4)), 120), 520)
    if max(iw, ih) > target:
        scale = target / max(iw, ih)
        im = im.resize((max(1, int(iw * scale)), max(1, int(ih * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    if radius:
        clip = f"clip_img_{doc._clip_id}"
        doc._clip_id += 1
        doc.defs.append(
            f'<clipPath id="{clip}"><rect x="{_fmt(dx)}" y="{_fmt(y)}" width="{_fmt(dw)}" height="{_fmt(dh)}" rx="{_fmt(radius)}"/></clipPath>'
        )
        doc.add(
            f'<image x="{_fmt(dx)}" y="{_fmt(y)}" width="{_fmt(dw)}" height="{_fmt(dh)}" '
            f'preserveAspectRatio="xMidYMid meet" clip-path="url(#{clip})" '
            f'href="data:image/png;base64,{b64}" xlink:href="data:image/png;base64,{b64}"/>'
        )
    else:
        doc.add(
            f'<image x="{_fmt(dx)}" y="{_fmt(y)}" width="{_fmt(dw)}" height="{_fmt(dh)}" '
            f'preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64}" '
            f'xlink:href="data:image/png;base64,{b64}"/>'
        )
    return y + dh


# ---------------------------------------------------------------------------
# Stack renderer used by every cell


def render_blocks(doc: Doc, x: float, y: float, w: float, blocks: Iterable[Any], theme: dict[str, str],
                  img_resolver) -> float:
    cy = y
    for block in blocks:
        kind = block[0]
        if kind == "space":
            cy += float(block[1])
            continue
        payload = block[1] if len(block) > 1 else None
        opts = block[2] if len(block) > 2 else {}
        opts = opts or {}
        if kind == "box":
            cy = render_box(doc, x, cy, w, payload, theme, size=opts.get("size", 13.3), weight=opts.get("weight"),
                            align=opts.get("align", "center"), pad_x=opts.get("pad_x", 11),
                            pad_y=opts.get("pad_y", 8.5), gap=opts.get("gap", 9), rx=opts.get("rx", 8),
                            variant=opts.get("variant", "box"), id=opts.get("id"), dash=opts.get("dash", False),
                            fill=opts.get("fill"), stroke=opts.get("stroke"), color=opts.get("color"),
                            left_bar=opts.get("left_bar"), letter_spacing=opts.get("letter_spacing"),
                            upper=opts.get("upper", False))
        elif kind == "head":
            size = opts.get("size", 12.6)
            weight = opts.get("weight", 700)
            text = payload.upper() if opts.get("upper", True) else payload
            lines = wrap_text(text, w - 6, size, weight)
            cy = render_box(doc, x, cy, w, text, theme, variant="note", size=size, weight=weight, align="left",
                            pad_x=opts.get("pad_x", 3), pad_y=opts.get("pad_y", 2), gap=opts.get("gap", 5),
                            color=opts.get("color") or theme["title"], letter_spacing=opts.get("letter_spacing", 0.6))
        elif kind == "note":
            cy = render_box(doc, x, cy, w, payload, theme, variant="note", size=opts.get("size", 12.0),
                            weight=opts.get("weight", 400), align=opts.get("align", "left"),
                            pad_x=opts.get("pad_x", 3), pad_y=opts.get("pad_y", 2), gap=opts.get("gap", 6),
                            color=opts.get("color") or theme["muted"])
        elif kind == "group":
            cy = _group_render(doc, x, cy, w, payload, theme, gap=opts.get("gap", 10),
                               pad_x=opts.get("pad_x", 10), pad_y=opts.get("pad_y", 10))
        elif kind == "table":
            cy = render_table(doc, x, cy, w, payload.get("headers") or [], payload.get("rows") or [],
                              theme, widths=payload.get("widths"), size=opts.get("size", 10.8),
                              gap=opts.get("gap", 10), pad_x=opts.get("pad_x", 5),
                              pad_y=opts.get("pad_y", 4.5), header_fill=opts.get("header_fill"),
                              row_fill=opts.get("row_fill"), alt_fill=opts.get("alt_fill"),
                              stroke=opts.get("stroke"))
        elif kind == "flow":
            cy = render_flow(doc, x, cy, w, payload["steps"], theme, gap=opts.get("gap", 10),
                             loop=payload.get("loop", False), size=opts.get("size", 12.9),
                             align=opts.get("align", "center"), variant=opts.get("variant", "box"),
                             fill=opts.get("fill"), stroke=opts.get("stroke"))
        elif kind == "img":
            spec = payload if isinstance(payload, dict) else {"id": payload}
            h = opts.get("h", spec.get("h", 110))
            src = img_resolver(spec["id"])
            if src is None:
                cy += 0
            else:
                top_pad = opts.get("top_pad", 2)
                cy = embed_image(doc, x, cy + top_pad, w, src=src, img_h=h,
                                 align=opts.get("align", "center"), max_w=opts.get("max_w"))
                cy += opts.get("gap", 8)
        elif kind == "donut":
            spec = payload
            size = opts.get("size", 140)
            cx = x + w / 2
            legend = spec.get("legend", True)
            cy = render_donut(doc, cx, cy + opts.get("top_pad", 2), size / 2, spec["segments"], theme,
                              center=spec.get("center"), center_sub=spec.get("center_sub"),
                              legend=legend)
            cy += opts.get("gap", 8)
        elif kind == "rule":
            doc.add(f'<line x1="{_fmt(x)}" y1="{_fmt(cy)}" x2="{_fmt(x + w)}" y2="{_fmt(cy)}" stroke="{opts.get("color", "#d8d8e4")}" stroke-width="1" stroke-dasharray="{opts.get("dash", "3 3")}"/>')
            cy += opts.get("gap", 8)
        else:
            raise ValueError(f"unknown block kind {kind!r}")
    return cy


# ---------------------------------------------------------------------------
# Poster composition


def _mix(c1: str, c2: str, t: float) -> str:
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(round(a[i] + (b[i] - a[i]) * t)):02x}" for i in range(3))


def _lighten(c: str, t: float) -> str:
    return _mix(c, "#ffffff", t)


def _darken(c: str, t: float) -> str:
    return _mix(c, "#000000", t)


def _chip(doc: Doc, x: float, y: float, text: str, *, size: float, weight: int, fill: str,
          stroke: str | None, color: str, pad_x: float = 10, pad_y: float = 5, rx: float = 12,
          letter_spacing: float = 0.0) -> tuple[float, float]:
    tw = text_width(text, size, weight) + letter_spacing * max(len(text) - 1, 0)
    w = tw + 2 * pad_x
    h = round(size * 1.22, 1) + 2 * pad_y
    doc.add(rect(x, y, w, h, fill=fill, stroke=stroke, rx=rx, sw=1.0))
    doc.add(text_el(x + pad_x, y + pad_y - 0.5, [text], size=size, weight=weight, fill=color,
                    letter_spacing=letter_spacing or None))
    return w, h


def _col_theme(col: dict[str, Any]) -> dict[str, str]:
    accent = col["accent"]
    return {
        **DEFAULT_THEME,
        "fill": "#ffffff",
        "stroke": _lighten(accent, 0.72),
        "pill_fill": "#ffffff",
        "pill_stroke": _lighten(accent, 0.66),
        "dark_fill": _darken(accent, 0.14),
        "dark_text": "#ffffff",
        "accent": accent,
        "title": "#332c4d",
        "text": "#2c2638",
        "muted": "#6a6380",
    }


_RAIL_BG = "#f8f6fc"
_RAIL_STROKE = "#e4def2"
_INK = "#2b2150"


def _render_header(doc: Doc, x0: float, y: float, inner: float, img_resolver) -> float:
    from . import guide_content as gc

    hd = gc.HEADER
    text_w = min(2300.0, inner - 400.0)
    # eyebrow chip
    _, eh = _chip(doc, x0, y, hd["eyebrow"], size=12.2, weight=700, fill="#ece4fb",
                  stroke="#c9b5ef", color="#5a3a9c", pad_x=14, pad_y=6.5, rx=14,
                  letter_spacing=1.0)
    ty = y + eh + 14
    title = hd["title"]
    tsize = 56.0
    doc.add(text_el(x0 - 2, ty, [title], size=tsize, weight=700, fill=_INK, letter_spacing=1.2))
    ty += round(tsize * 1.22, 1) + 8
    sub_lines = wrap_text(hd["subtitle"], text_w, 15.2, 400)
    doc.add(text_el(x0, ty, sub_lines, size=15.2, weight=400, fill="#544d6d", lh=20.4))
    ty += _block_height(len(sub_lines), 15.2) + 6
    # badges
    badges = hd["badges"]
    bgap = 14.0
    bw = (text_w - bgap * (len(badges) - 1)) / len(badges)
    bh = 58.0
    for i, (bt, bs, accent, light) in enumerate(badges):
        bx = x0 + i * (bw + bgap)
        doc.add(rect(bx, ty, bw, bh, fill=light, stroke=accent, rx=10, sw=1.3))
        doc.add(rect(bx + 6, ty + 8, 4, bh - 16, fill=accent, rx=2))
        doc.add(text_el(bx + 18, ty + 8, [bt], size=13.4, weight=700, fill=accent, letter_spacing=0.4))
        doc.add(text_el(bx + 18, ty + 30, [bs], size=11.3, weight=500, fill="#5f5876"))
    ty += bh
    # header illustration top-right
    img_x = x0 + inner - 360
    img_top = y - 6
    src = img_resolver(1)
    if src is not None:
        embed_image(doc, img_x, img_top, 360, src=src, img_h=226, align="right", max_w=360)
    # dark rule banner
    by = max(ty + 16, img_top + 232)
    btext = hd["banner"]
    bsize = 13.0
    blines = wrap_text(btext, inner - 40, bsize, 600)
    bh2 = _block_height(len(blines), bsize) + 22
    doc.add(rect(x0, by, inner, bh2, fill="#4a2d7a", rx=11))
    doc.add(rect(x0 + 8, by + 9, 4, bh2 - 18, fill="#b79be8", rx=2))
    doc.add(text_el(x0 + inner / 2, by + 11, blines, size=bsize, weight=600, fill="#ffffff",
                    anchor="middle", lh=17.6))
    return by + bh2


def _render_col_headers(doc: Doc, x0: float, y: float, rail_x: float, rail_w: float,
                        col_x: dict[str, float], cols: list[dict[str, Any]]) -> float:
    hh = 58.0
    for col in cols:
        tl = wrap_text(col["title"], col["w"] - 26, 13.4, 700)
        sl = wrap_text(col["sub"], col["w"] - 26, 11.0, 500)
        need = 11 + _block_height(len(tl), 13.4) + 3 + _block_height(len(sl), 11.0) + 10
        hh = max(hh, need)
    # rail header
    doc.add(rect(rail_x, y, rail_w, hh, fill="#3a2d5e", rx=11))
    doc.add(text_el(rail_x + 14, y + 11, ["ЭТАПЫ · 0 → 5"], size=13.4, weight=700, fill="#ffffff",
                    letter_spacing=0.5))
    doc.add(text_el(rail_x + 14, y + 33, ["ось часов · доли языков"], size=11.0, weight=500,
                    fill="#d9d0ef"))
    for col in cols:
        cx = col_x[col["key"]]
        doc.add(rect(cx, y, col["w"], hh, fill=col["head_bg"], rx=11))
        tl = wrap_text(col["title"], col["w"] - 26, 13.4, 700)
        sl = wrap_text(col["sub"], col["w"] - 26, 11.0, 500)
        doc.add(text_el(cx + 13, y + 10, tl, size=13.4, weight=700, fill="#ffffff",
                        letter_spacing=0.3))
        sy = y + 10 + _block_height(len(tl), 13.4) + 3
        doc.add(text_el(cx + 13, sy, sl, size=11.0, weight=500, fill="#ffffff", opacity=0.84))
    return y + hh


def _render_stage_header(doc: Doc, x: float, y: float, w: float, st: dict[str, Any]) -> float:
    doc.add(rect(x, y, 46, 46, fill="#4a2d7a", rx=11))
    doc.add(text_el(x + 23, y + 8, [str(st["num"])], size=25, weight=700, fill="#ffffff",
                    anchor="middle"))
    tx = x + 56
    tw = w - 56
    tl = wrap_text(st["title"], tw, 14.8, 700)
    doc.add(text_el(tx, y - 2, tl, size=14.8, weight=700, fill=_INK, lh=18.6))
    cy = y + _block_height(len(tl), 14.8) + 6
    _, ch = _chip(doc, x, cy, st["hours"], size=11.2, weight=700, fill="#ede5fb",
                  stroke="#c9b5ef", color="#5a3a9c", pad_x=9, pad_y=4.2, rx=11)
    return cy + ch + 9


def _footer_note(doc: Doc, x: float, y: float, w: float, num: int, title: str, text: str) -> float:
    cx, cy = x + 9.5, y + 9.5
    doc.add(f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="9.5" fill="#ece4fb" stroke="#c9b5ef" stroke-width="1"/>')
    doc.add(text_el(cx, y + 2.6, [str(num)], size=10.2, weight=700, fill="#5a3a9c", anchor="middle"))
    tx = x + 25
    tw = w - 25
    tl = wrap_text(title, tw, 11.7, 700)
    doc.add(text_el(tx, y - 1, tl, size=11.7, weight=700, fill=_INK, lh=14.6))
    ty = y - 1 + _block_height(len(tl), 11.7) + 1.5
    bl = wrap_text(text, tw, 11.0, 400)
    doc.add(text_el(tx, ty, bl, size=11.0, weight=400, fill="#4c4664", lh=14.0))
    return ty + _block_height(len(bl), 11.0) + 10.0


def _footer_note_height(w: float, title: str, text: str) -> float:
    tw = w - 25
    tl = wrap_text(title, tw, 11.7, 700)
    bl = wrap_text(text, tw, 11.0, 400)
    return _block_height(len(tl), 11.7) + 1.5 + _block_height(len(bl), 11.0) + 11.0


def _best_splits(heights: list[float], k: int = 3) -> list[tuple[int, int]]:
    """Contiguous split of items into k columns minimising the tallest column."""
    n = len(heights)
    best: tuple[float, tuple[int, ...]] | None = None
    # choose k-1 cut positions among 1..n-1
    def rec(start: int, left: int, cuts: list[int]) -> None:
        nonlocal best
        if left == 0:
            parts = []
            prev = 0
            for c in cuts + [n]:
                parts.append(sum(heights[prev:c]))
                prev = c
            m = max(parts)
            if best is None or m < best[0]:
                best = (m, tuple(cuts))
            return
        for c in range(start, n - left + 1):
            rec(c + 1, left - 1, cuts + [c])
    if n and k > 1:
        rec(1, k - 1, [])
    cuts = list(best[1]) if best else []
    bounds = [0] + cuts + [n]
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]


def _render_footer(doc: Doc, x0: float, y: float, inner: float, img_resolver) -> float:
    from . import guide_content as gc

    ft = gc.FOOTER
    # title band + illustration
    band_h = 62.0
    band_w = inner - 150.0
    doc.add(rect(x0, y, band_w, band_h, fill="#2e2452", rx=12))
    doc.add(text_el(x0 + 22, y + 11, [ft["title"]], size=17.0, weight=700, fill="#ffffff",
                    letter_spacing=1.6))
    doc.add(text_el(x0 + 22, y + 37, ["словарь терминов · научная база · недельный ритм"],
                    size=11.2, weight=500, fill="#cfc6e8"))
    src = img_resolver(2)
    if src is not None:
        embed_image(doc, x0 + inner - 142, y - 4, 142, src=src, img_h=68, align="right", max_w=142)
    notes_top = y + band_h + 16

    notes = ft["notes"]
    gutter = 22.0
    col_w = (inner - gutter * 2) / 3.0
    heights = [_footer_note_height(col_w, t, b) for t, b in notes]
    splits = _best_splits(heights)
    bottom = notes_top
    for ci, (a, b) in enumerate(splits):
        cx = x0 + ci * (col_w + gutter)
        cy = notes_top
        for idx in range(a, b):
            t, body = notes[idx]
            cy = _footer_note(doc, cx, cy, col_w, idx + 1, t, body)
        bottom = max(bottom, cy - 10)

    y2 = bottom + 18
    sci_w = round(inner * 0.575)
    gap = 22.0
    rhythm_w = inner - sci_w - gap
    base = {**DEFAULT_THEME, "fill": "#f7f5fc", "stroke": "#d8d2ea", "title": "#2e2452",
            "text": "#3c3654", "muted": "#6a6380", "pill_fill": "#ffffff",
            "pill_stroke": "#ddd7ec"}
    b1 = _group_render(doc, x0, y2, sci_w, {
        "title": ft["science_title"], "items": ["• " + s for s in ft["science"]],
        "variant": "text", "fill": "#f7f5fc", "stroke": "#d8d2ea", "title_size": 13.0,
        "item_size": 11.9, "id": "science",
    }, base, gap=0, pad_x=14, pad_y=12)
    rhythm_items = []
    for a, b in ft["rhythm"]:
        rhythm_items.append(f"{a} — {b}")
    b2 = _group_render(doc, x0 + sci_w + gap, y2, rhythm_w, {
        "title": ft["rhythm_title"], "items": rhythm_items, "variant": "list",
        "fill": "#f7f5fc", "stroke": "#d8d2ea", "title_size": 13.0, "item_size": 11.7,
        "pill_fill": "#ffffff", "pill_stroke": "#ddd7ec", "id": "rhythm",
    }, base, gap=0, pad_x=14, pad_y=12)
    bottom2 = max(b1, b2)
    cl = wrap_text(ft["credit"], inner - 40, 10.7, 500)
    doc.add(text_el(x0 + inner / 2, bottom2 + 13, cl, size=10.7, weight=500, fill="#7d7794",
                    anchor="middle", lh=14.2))
    return bottom2 + 13 + _block_height(len(cl), 10.7)


def build_guide(output_svg: Path | str = GUIDE_SVG, output_png: Path | str | None = GUIDE_PNG,
                *, manifest_path: Path | str = GUIDE_IMAGES_MANIFEST, render_png: bool = True,
                png_width: int | None = None) -> dict[str, Any]:
    """Compose the trilingual roadmap, write the SVG and (optionally) the PNG."""
    from . import guide_content as gc

    svg_path = Path(output_svg)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    mpath = Path(manifest_path)
    manifest: dict[str, dict[str, Any]] = {}
    if mpath.exists():
        manifest = json.loads(mpath.read_text(encoding="utf-8"))

    def img_resolver(i: int) -> Path | None:
        entry = manifest.get(str(i))
        if not entry:
            return None
        p = deck_images.IMAGES_DIR / entry["file"]
        return p if p.exists() else None

    cols = gc.COLUMNS
    M = 44.0
    GAP = 16.0
    RAIL_W = 300.0
    rail_x = M
    first_col_x = M + RAIL_W + GAP
    col_x: dict[str, float] = {}
    cx = first_col_x
    for col in cols:
        col_x[col["key"]] = cx
        cx += col["w"] + GAP
    total_w = cx - GAP + M
    W = total_w
    inner = W - 2 * M

    themes = {col["key"]: _col_theme(col) for col in cols}
    rail_theme = {**_col_theme({"accent": "#6f4fb0"})}

    doc = Doc()
    header_bottom = _render_header(doc, M, 36.0, inner, img_resolver)
    col_header_top = header_bottom + 16
    col_header_bottom = _render_col_headers(doc, M, col_header_top, rail_x, RAIL_W, col_x, cols)
    stages_top = col_header_bottom + 12

    # --- measure and lay out every stage row in a scratch document ---------
    scratch = Doc()
    rows: list[dict[str, Any]] = []
    row_y = stages_top
    for st in gc.STAGES:
        cy_rail = _render_stage_header(scratch, rail_x + 14, row_y + 14, RAIL_W - 28, st)
        b_rail = render_blocks(scratch, rail_x + 14, cy_rail, RAIL_W - 28,
                               st["cells"].get("rail", []), rail_theme, img_resolver)
        bottoms = [b_rail]
        for col in cols:
            ckey = col["key"]
            cxx = col_x[ckey] + 11
            cww = col["w"] - 22
            b = render_blocks(scratch, cxx, row_y + 14, cww, st["cells"].get(ckey, []),
                              themes[ckey], img_resolver)
            bottoms.append(b)
        row_bottom = max(bottoms) + 4
        rows.append({"y": row_y, "bottom": row_bottom, "stage": st})
        row_y = row_bottom + 18
    stages_bottom = rows[-1]["bottom"] + 12

    # --- backgrounds behind lanes and stage dividers ------------------------
    bglayers: list[str] = []
    bglayers.append(rect(rail_x, stages_top, RAIL_W, stages_bottom - stages_top,
                         fill=_RAIL_BG, stroke=_RAIL_STROKE, rx=12, sw=1.1))
    for col in cols:
        bglayers.append(rect(col_x[col["key"]], stages_top, col["w"],
                             stages_bottom - stages_top, fill=col["bg"],
                             stroke=_lighten(col["accent"], 0.78), rx=12, sw=1.1))
    milestones = ["языки запущены", "≈ 200 ч", "≈ 800 ч", "≈ 1500 ч", "≈ 2500 ч"]
    for i, row in enumerate(rows[:-1]):
        dy = row["bottom"] + 9
        bglayers.append(
            f'<line x1="{_fmt(M)}" y1="{_fmt(dy)}" x2="{_fmt(W - M)}" y2="{_fmt(dy)}" '
            f'stroke="#c9c2dd" stroke-width="1.2" stroke-dasharray="4 5"/>'
        )
        lab = milestones[i] if i < len(milestones) else ""
        if lab:
            lw = text_width(lab, 11.0, 700) + 22
            lx = W - M - lw - 4
            bglayers.append(rect(lx, dy - 10.5, lw, 21, fill="#ffffff", stroke="#c9c2dd", rx=10.5, sw=1.0))
            bglayers.append(text_el(lx + lw / 2, dy - 10.5 + 4.2, [lab], size=11.0, weight=700,
                                    fill="#6f4fb0", anchor="middle"))

    # --- append stage content, then footer ---------------------------------
    doc.defs.extend(scratch.defs)
    doc.body.extend(scratch.body)
    footer_bottom = _render_footer(doc, M, stages_bottom + 26, inner, img_resolver)
    H = footer_bottom + M - 8

    canvas_bg = rect(0, 0, W, H, fill="#fbfaff")
    body = [canvas_bg] + bglayers + doc.body
    defs = "".join(f"<defs>{d}</defs>" for d in doc.defs)
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{_fmt(W)}" height="{_fmt(H)}" viewBox="0 0 {_fmt(W)} {_fmt(H)}">\n'
        '<title>Трёхъязычный маршрут: японский + корейский + китайский одновременно</title>\n'
        '<desc>Подробная карта одновременного изучения трёх языков по шести этапам: '
        'стратегия, японский, корейский, китайский, синергия и щит, погружение, общение, инструменты. '
        'Иллюстрации Irasutoya.</desc>\n'
        + defs + "\n" + "\n".join(body) + "\n</svg>\n"
    )
    svg_path.write_text(svg, encoding="utf-8")

    out_png: Path | None = None
    if render_png and output_png is not None:
        out_png = Path(output_png)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        try:
            import resvg_py
            png_bytes = resvg_py.svg_to_bytes(svg_path=str(svg_path),
                                              width=int(png_width or W), background="#fbfaff")
            out_png.write_bytes(bytes(png_bytes))
        except ImportError:
            print("resvg_py is not installed — PNG skipped (pip install resvg-py).")
            out_png = None

    return {
        "svg": str(svg_path),
        "png": str(out_png) if out_png else None,
        "width": W,
        "height": H,
        "rows": [{"stage": r["stage"]["num"], "y": r["y"], "bottom": r["bottom"]} for r in rows],
        "images": len([1 for v in manifest.values() if (deck_images.IMAGES_DIR / v.get("file", "")).exists()]),
    }
