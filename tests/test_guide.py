"""Tests for the trilingual roadmap generator (guides/trilingual-roadmap.svg)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from zhongwen_deck import guide, guide_content as gc, images


def test_columns_priority_order() -> None:
    keys = [c["key"] for c in gc.COLUMNS]
    assert keys == ["strategy", "jp", "kr", "zh", "synergy", "input", "output", "tools"]
    # priority 1: Japanese, 2: Korean, 3: Chinese
    assert keys.index("jp") < keys.index("kr") < keys.index("zh")


def test_every_stage_has_all_lanes() -> None:
    assert len(gc.STAGES) == 6
    expected = [c["key"] for c in gc.COLUMNS] + ["rail"]
    for i, stage in enumerate(gc.STAGES):
        assert stage["num"] == str(i)
        for key in expected:
            assert key in stage["cells"], f"stage {i} missing lane {key}"
            assert stage["cells"][key], f"stage {i} lane {key} is empty"
        # every stage references at least one illustration
        kinds = [b[0] for b in stage["cells"]["rail"]]
        assert "img" in kinds


def test_guide_images_manifest_matches_queries() -> None:
    queries = images.load_queries(guide.ROOT / "data" / "guide_image_queries.tsv")
    assert len(queries) == 47
    manifest = json.loads(guide.GUIDE_IMAGES_MANIFEST.read_text(encoding="utf-8"))
    assert set(manifest) == {str(i) for i in queries}
    for entry in manifest.values():
        path = images.IMAGES_DIR / entry["file"]
        assert path.exists(), f"missing illustration {path}"
        assert path.stat().st_size > 1000


def test_build_guide_writes_svg(tmp_path: Path) -> None:
    out_svg = tmp_path / "guide.svg"
    info = guide.build_guide(output_svg=out_svg, output_png=None, render_png=False)
    assert out_svg.exists()
    assert info["png"] is None
    assert info["width"] > 3000
    assert info["height"] > 4500
    assert len(info["rows"]) == 6
    svg = out_svg.read_text(encoding="utf-8")
    assert svg.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert 'xmlns:xlink="http://www.w3.org/1999/xlink"' in svg
    for st in gc.STAGES:
        # stage titles are wrapped into lines; every line must be present
        for line in guide.wrap_text(st["title"], 300 - 28 - 56, 14.8, 700):
            assert guide.esc(line) in svg
    for needle in ["ТРЁХЪЯЗЫЧНЫЙ МАРШРУТ", "ПОЯСНЕНИЯ И ИСТОЧНИКИ", "НЕДЕЛЬНЫЙ РИТМ", "日本語", "한국어", "中文"]:
        assert needle in svg
    # all 47 illustrations are embedded as base64 PNG data URIs (some reused across lanes)
    assert svg.count("data:image/png;base64,") >= 94  # href + xlink:href per image
    assert svg.count("<image ") >= 47
    # rows must not overlap and must be ordered
    rows = info["rows"]
    for a, b in zip(rows, rows[1:]):
        assert a["bottom"] < b["y"]


def test_font_stack_covers_cjk() -> None:
    # resvg breaks advances on mixed-script runs if the first family lacks CJK
    assert guide.FONT_FAMILY.lstrip("'").startswith("Noto Sans KR")


@pytest.mark.parametrize("script", ["日本語", "한국어", "中文", "手紙 — письмо"])
def test_text_width_positive(script: str) -> None:
    assert guide.text_width(script, 13.0) > 0
    lines = guide.wrap_text(script * 20, 120.0, 13.0)
    assert len(lines) > 1
