"""Extract the HSK 1 (300), HSK 2 (200) or HSK 3 (500 words) vocabulary from the
official 2025 Syllabus for the Chinese Proficiency Test PDF (HSK 3.0).

Usage:
    python scripts/extract_official.py
    python scripts/extract_official.py --level hsk2
    python scripts/extract_official.py --level hsk3
    python scripts/extract_official.py --pdf path/to/syllabus.pdf --check-only

The PDF is downloaded from chinesetest.cn (the official Chinese Tests
Service Website) and cached in .cache/.  The output is data/hsk1_official.tsv,
data/hsk2_official.tsv or data/hsk3_official.tsv.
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
HSK2_EXPECTED_COUNT = 200
HSK3_EXPECTED_COUNT = 500

LEVELS = {
    "hsk1": {
        "level": 1,
        "first_number": 1,
        "count": EXPECTED_COUNT,
        "signature": ["1", "1", "爱", "ài", "动", "2"],
        "out": DATA_DIR / "hsk1_official.tsv",
        "metadata": DATA_DIR / "source_metadata.json",
    },
    "hsk2": {
        "level": 2,
        "first_number": 301,
        "count": HSK2_EXPECTED_COUNT,
        "signature": ["301", "2", "啊", "a", "助"],
        "out": DATA_DIR / "hsk2_official.tsv",
        "metadata": DATA_DIR / "hsk2_source_metadata.json",
    },
    "hsk3": {
        "level": 3,
        "first_number": 501,
        "count": HSK3_EXPECTED_COUNT,
        "signature": ["501", "3", "阿姨", "āyí", "名"],
        "out": DATA_DIR / "hsk3_official.tsv",
        "metadata": DATA_DIR / "hsk3_source_metadata.json",
    },
}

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


def find_start_page(doc, signature: list[str]) -> int:
    """Find the first page of a vocabulary table (identified by its first row)."""
    width = len(signature)
    for i in range(doc.page_count):
        lines = page_lines(doc, i)
        # Header lines have already been stripped by page_lines().  The HSK 2
        # table starts partway down page 87, after the last HSK 1 rows.
        for start in range(0, len(lines) - width + 1):
            if lines[start : start + width] == signature:
                return i
    raise RuntimeError(f"Could not locate vocabulary table starting with {signature} in the PDF")


def parse_rows(
    doc,
    *,
    level: int = 1,
    first_number: int = 1,
    count: int = ROW_COUNT,
    signature: list[str] | None = None,
) -> list[dict]:
    if signature is None:
        signature = (
            ["1", "1", "爱", "ài", "动", "2"]
            if level == 1
            else LEVELS[f"hsk{level}"]["signature"]
        )
    start = find_start_page(doc, signature)
    rows: list[dict] = []
    expected = first_number
    last_number = first_number + count - 1
    page_idx = start
    while expected <= last_number:
        if page_idx >= doc.page_count:
            raise RuntimeError(f"Reached end of PDF while looking for row {expected}")
        lines = page_lines(doc, page_idx)
        i = 0
        while i < len(lines) and expected <= last_number:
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
            if not re.match(rf"^{level}(（[\d-]+）)*$", level_raw):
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
    parser.add_argument("--level", choices=sorted(LEVELS), default="hsk1")
    parser.add_argument("--pdf", type=Path, default=CACHE_DIR / "hsk_syllabus_1219.pdf")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    spec = LEVELS[args.level]
    out_path = args.out or spec["out"]

    pdf_path = args.pdf
    if not pdf_path.exists():
        if args.check_only:
            raise SystemExit(f"PDF not found: {pdf_path}")
        pdf_path = download_pdf(pdf_path, force=args.force_download)

    import pymupdf  # imported lazily so --help works without the dependency

    doc = pymupdf.open(pdf_path)
    count = spec["count"]
    first_number = spec["first_number"]
    rows = parse_rows(doc, level=spec["level"], first_number=first_number, count=count)
    if len(rows) != count:
        raise RuntimeError(f"Expected {count} rows, got {len(rows)}")
    if [r["number"] for r in rows] != list(range(first_number, first_number + count)):
        raise RuntimeError(
            f"Row numbering is not contiguous {first_number}..{first_number + count - 1}"
        )
    if args.level == "hsk1" and len({r["word"] for r in rows}) != count:
        dupes = sorted({r["word"] for r in rows if [x["word"] for x in rows].count(r["word"]) > 1})
        raise RuntimeError(f"Duplicate cleaned words in HSK 1 table: {dupes}")

    if args.check_only:
        existing = list(csv.DictReader(out_path.open(encoding="utf-8"), delimiter="\t"))
        same = source_rows_match(rows, existing)
        print(f"Checked {len(rows)} rows against {out_path}: {'OK' if same else 'DIFFERENT'}")
        return 0 if same else 1

    write_tsv(rows, out_path)
    if args.level == "hsk1":
        notes = [
            "Extracted directly from the official PDF table (columns: 序号/等级/词语/拼音/词性).",
            "Trailing sense digits were stripped from word_raw (本1 -> 本, 点1 -> 点, 和1 -> 和, 会1 -> 会, 两1 -> 两, 喂1 -> 喂).",
            "Pinyin apostrophe normalized (nǚ’ér -> nǚ'ér); 谁 uses the primary reading shéi (the syllabus lists shéi/shuí).",
            "The official level column also records later levels in parentheses, e.g. 1（4）; every row is introduced at HSK 1.",
            "Part of speech is empty where the official table leaves it empty.",
        ]
    elif args.level == "hsk2":
        notes = [
            "Extracted directly from the official PDF table (columns: 序号/等级/词语/拼音/词性).",
            "Rows 301-500 are the 200 new words introduced at HSK 2 (HSK 3.0).",
            "Trailing sense digits were stripped from word_raw (别1 -> 别, 打1 -> 打, 等1 -> 等, 点2 -> 点, 花1/花2 -> 花, 面1 -> 面, 站1 -> 站).",
            "The cleaned list intentionally keeps homographs introduced as separate senses at HSK 2: 花 (verb/noun) and 过 (guò verb / guo particle). 点 was already introduced at HSK 1 and gains a second sense at HSK 2.",
            "Pinyin apostrophe normalized; part of speech is empty where the official table leaves it empty.",
        ]
    else:
        notes = [
            "Extracted directly from the official PDF table (columns: 序号/等级/词语/拼音/词性).",
            "Rows 501-1000 are the 500 new words introduced at HSK 3 (HSK 3.0).",
            "Trailing sense digits were stripped from word_raw (会2 -> 会, 站2 -> 站, 才1 -> 才).",
            "The cleaned list intentionally keeps homographs introduced as separate senses at HSK 3: 会 (huì noun), 站 (zhàn verb), 长 (zhǎng verb) and 只 (zhǐ adverb), plus 得 (dé/děi), 地 (dì noun), 过去 (guòqù noun) and 还 (huán verb) whose other senses appeared at earlier levels.",
            "Pinyin apostrophe normalized; part of speech is empty where the official table leaves it empty.",
        ]
    meta = {
        "source_url": OFFICIAL_PDF_URL,
        "syllabus_page": SYLLABUS_PAGE,
        "source_sha256": sha256(pdf_path),
        "source_pages": f"{rows[0]['pdf_page']}-{rows[-1]['pdf_page']}",
        "edition": SOURCE_EDITION,
        "implementation_date": IMPLEMENTATION_DATE,
        "count": len(rows),
        "first_number": first_number,
        "last_number": rows[-1]["number"],
        "notes": notes,
    }
    spec["metadata"].write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(rows)} rows -> {out_path}")
    print(f"SHA-256 of official PDF: {meta['source_sha256']}")
    print(f"Pages {meta['source_pages']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
