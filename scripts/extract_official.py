"""Extract the 300 HSK 1 (2025 syllabus, effective 2026-07-01) words
directly from the official Syllabus for the Chinese Proficiency Test PDF.

Usage:
    python scripts/extract_official.py
    python scripts/extract_official.py --pdf path/to/syllabus.pdf --check-only

The PDF is downloaded from chinesetest.cn (the official Chinese Tests
Service Website) and cached in .cache/.  The output is data/hsk1_official.tsv.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / ".cache"

OFFICIAL_PDF_URL = (
    "https://hsk.cn-bj.ufileos.com/3.0/"
    "%E6%96%B0%E7%89%88HSK%E8%80%83%E8%AF%95%E5%A4%A7%E7%BA%B21219.pdf"
)
SYLLABUS_PAGE = "https://www.chinesetest.cn/syllabus"
SOURCE_EDITION = "2025-11"
IMPLEMENTATION_DATE = "2026-07-01"
EXPECTED_COUNT = 300

# Column headers are repeated on every table page, and the official PDF
# repeats a "汉考国际" watermark/footer on every page.
HEADER_LINES = {"序号", "等级", "词语", "拼音", "词性"}
WATERMARK_PREFIX = "汉考国际"
WATERMARK_LINES = {"际", "汉"}
ROW_COUNT = 300

POS_RE = re.compile(r"^[\u3400-\u9fff、（）()]+$")
TRAILING_SENSE_RE = re.compile(r"^(?P<word>.*?)(?P<sense>\d+)$")


def download_pdf(dest: Path, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return dest
    print(f"Downloading official syllabus PDF -> {dest}")
    req = urllib.request.Request(
        OFFICIAL_PDF_URL,
        headers={"User-Agent": "zhongwen-deck/1.0 (HSK 1 deck builder)"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        payload = resp.read()
    if not payload.startswith(b"%PDF"):
        raise RuntimeError("Downloaded file is not a PDF")
    dest.write_bytes(payload)
    return dest


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_word(raw: str) -> str:
    """Remove the official superscript-like sense number, e.g. 本1 -> 本."""
    raw = raw.strip()
    m = TRAILING_SENSE_RE.match(raw)
    if m and m.group("word"):
        return m.group("word")
    return raw


def normalized_pinyin(raw: str) -> str:
    p = re.sub(r"\s+", " ", raw.strip()).replace("\u2019", "'")
    # The syllabus gives the two accepted readings of 谁 as shéi/shuí.
    # We use the modern standard reading on the card; the sentence pinyin
    # also uses shéi.
    if p == "shéi/shuí":
        p = "shéi"
    return p


def source_rows_match(rows: list[dict], existing: list[dict]) -> bool:
    def signature(row: dict) -> tuple[str, str, str, str]:
        return (str(row["number"]), row["word"], row["pinyin"], row["pos"])

    return [signature(row) for row in rows] == [signature(row) for row in existing]


def page_lines(doc, page_index: int) -> list[str]:
    out: list[str] = []
    for line in doc[page_index].get_text().splitlines():
        s = line.strip()
        if not s or s in HEADER_LINES:
            continue
        if s.startswith(WATERMARK_PREFIX) or s in WATERMARK_LINES:
            continue
        out.append(s)
    return out


def find_start_page(doc) -> int:
    """Find the first page of the HSK 1 vocabulary table."""
    for i in range(doc.page_count):
        lines = page_lines(doc, i)
        # Header lines have already been stripped by page_lines().
        if lines[:6] == ["1", "1", "爱", "ài", "动", "2"]:
            return i
    raise RuntimeError("Could not locate the HSK 1 vocabulary table in the PDF")


def parse_rows(doc) -> list[dict]:
    start = find_start_page(doc)
    rows: list[dict] = []
    expected = 1
    page_idx = start
    # Keep a rolling buffer of (pdf_page_number, text) for the current page.
    while expected <= ROW_COUNT:
        if page_idx >= doc.page_count:
            raise RuntimeError(f"Reached end of PDF while looking for row {expected}")
        lines = page_lines(doc, page_idx)
        i = 0
        while i < len(lines) and expected <= ROW_COUNT:
            if lines[i] != str(expected):
                i += 1
                continue
            # Found the row number.  The next three cells are mandatory:
            # level, word, pinyin.  The part of speech is optional in the
            # official table (e.g. 不客气 / 打电话 / 没关系 / 你好 / 下雨 / 做饭).
            if i + 3 >= len(lines):
                raise RuntimeError(
                    f"Row {expected} is truncated at the bottom of PDF page {page_idx + 1}"
                )
            level_raw = lines[i + 1]
            raw_word = lines[i + 2]
            pinyin_raw = lines[i + 3]
            if not re.match(r"^1(（\d+）)*$", level_raw):
                raise RuntimeError(
                    f"Row {expected}: unexpected level cell {level_raw!r} "
                    f"on PDF page {page_idx + 1}"
                )
            pos = ""
            consumed = 4
            if i + 4 < len(lines) and POS_RE.match(lines[i + 4]):
                pos = lines[i + 4]
                consumed = 5
            rows.append(
                {
                    "number": expected,
                    "level_raw": level_raw,
                    "word_raw": raw_word,
                    "word": clean_word(raw_word),
                    "pinyin": normalized_pinyin(pinyin_raw),
                    "pos": pos,
                    "pdf_page": page_idx + 1,
                }
            )
            i += consumed
            expected += 1
        page_idx += 1
    return rows


def write_tsv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["number", "word", "pinyin", "pos", "level_raw", "word_raw", "pdf_page"],
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in writer.fieldnames})


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=CACHE_DIR / "hsk_syllabus_1219.pdf")
    parser.add_argument("--out", type=Path, default=DATA_DIR / "hsk1_official.tsv")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()

    pdf_path = args.pdf
    if not pdf_path.exists():
        if args.check_only:
            raise SystemExit(f"PDF not found: {pdf_path}")
        pdf_path = download_pdf(pdf_path, force=args.force_download)

    import pymupdf  # imported lazily so --help works without the dependency

    doc = pymupdf.open(pdf_path)
    rows = parse_rows(doc)
    if len(rows) != EXPECTED_COUNT:
        raise RuntimeError(f"Expected {EXPECTED_COUNT} rows, got {len(rows)}")
    if [r["number"] for r in rows] != list(range(1, EXPECTED_COUNT + 1)):
        raise RuntimeError("Row numbering is not contiguous 1..300")
    if len({r["word"] for r in rows}) != EXPECTED_COUNT:
        dupes = sorted({r["word"] for r in rows if [x["word"] for x in rows].count(r["word"]) > 1})
        raise RuntimeError(f"Duplicate cleaned words in HSK 1 table: {dupes}")

    if args.check_only:
        existing = list(csv.DictReader(args.out.open(encoding="utf-8"), delimiter="\t"))
        same = source_rows_match(rows, existing)
        print(f"Checked {len(rows)} rows against {args.out}: {'OK' if same else 'DIFFERENT'}")
        return 0 if same else 1

    write_tsv(rows, args.out)
    meta = {
        "source_url": OFFICIAL_PDF_URL,
        "syllabus_page": SYLLABUS_PAGE,
        "source_sha256": sha256(pdf_path),
        "source_pages": f"{rows[0]['pdf_page']}-{rows[-1]['pdf_page']}",
        "edition": SOURCE_EDITION,
        "implementation_date": IMPLEMENTATION_DATE,
        "count": len(rows),
        "notes": [
            "Extracted directly from the official PDF table (columns: 序号/等级/词语/拼音/词性).",
            "Trailing sense digits were stripped from word_raw (本1 -> 本, 点1 -> 点, 和1 -> 和, 会1 -> 会, 两1 -> 两, 喂1 -> 喂).",
            "Pinyin apostrophe normalized (nǚ’ér -> nǚ'ér); 谁 uses the primary reading shéi (the syllabus lists shéi/shuí).",
            "The official level column also records later levels in parentheses, e.g. 1（4）; every row is introduced at HSK 1.",
            "Part of speech is empty where the official table leaves it empty.",
        ],
    }
    (DATA_DIR / "source_metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(rows)} rows -> {args.out}")
    print(f"SHA-256 of official PDF: {meta['source_sha256']}")
    print(f"Pages {meta['source_pages']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
