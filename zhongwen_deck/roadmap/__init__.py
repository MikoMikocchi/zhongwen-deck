"""Detailed trilingual roadmap content, assembled from per-stage modules."""

from __future__ import annotations

from .meta import COLUMNS, COL_BY_KEY, FOOTER, HEADER
from .s0 import S0
from .s1 import S1
from .s2 import S2
from .s3 import S3
from .s4 import S4
from .s5 import S5

STAGES = [S0, S1, S2, S3, S4, S5]

__all__ = ["COLUMNS", "COL_BY_KEY", "FOOTER", "HEADER", "STAGES", "S0", "S1", "S2", "S3", "S4", "S5"]
