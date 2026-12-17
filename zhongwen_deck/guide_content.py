"""Compatibility re-export of the detailed roadmap content.

The content lives in :mod:`zhongwen_deck.roadmap` (per-stage modules); this
module keeps the historical import path ``zhongwen_deck.guide_content``.
"""

from __future__ import annotations

from .roadmap import COL_BY_KEY, COLUMNS, FOOTER, HEADER, STAGES
from .roadmap.blocks import (box, dark, donut, donut3, flow, gkv, glist, gpills,
                             gsteps, gtable, gtext, head, img, note, pill, space,
                             warn)

__all__ = [
    "COLUMNS", "COL_BY_KEY", "HEADER", "FOOTER", "STAGES",
    "box", "dark", "pill", "warn", "head", "note", "space", "img", "flow",
    "donut", "donut3", "glist", "gpills", "gtext", "gsteps", "gkv", "gtable",
]
