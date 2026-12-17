"""Download Irasutoya illustrations for the trilingual roadmap into data/images/.

Uses the same mechanism as the card deck (``zhongwen_deck.images``): the
unofficial API https://irasutoya.euiyun.com is queried through /api/semantic +
/api/items, the illustration whose title matches the query best (score >= 0.55)
is kept, and a 400 px PNG is downloaded.

Queries live in data/guide_image_queries.tsv, results in data/guide_images.json,
files are data/images/guide_NNNN.png (NNNN = id from the TSV).

Usage:
    python scripts/fetch_guide_images.py
    python scripts/fetch_guide_images.py --force
    python scripts/fetch_guide_images.py --id 1 --id 19 --force
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck import images  # noqa: E402

QUERIES_TSV = ROOT / "data" / "guide_image_queries.tsv"
IMAGES_JSON = ROOT / "data" / "guide_images.json"
IMAGE_PREFIX = "guide_"


def load_scenes(path: Path = QUERIES_TSV) -> dict[int, str]:
    """Read id -> scene description from the query TSV."""
    scenes: dict[int, str] = {}
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = (line.split("\t") + ["", "", "", ""])[:4]
        scenes[int(parts[0])] = parts[1].strip()
    return scenes


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Refetch illustrations that already exist")
    parser.add_argument("--id", type=int, action="append", help="Only these ids (repeatable)")
    args = parser.parse_args()

    queries = images.load_queries(QUERIES_TSV)
    scenes = load_scenes(QUERIES_TSV)
    images.fetch_images(
        queries,
        scenes,
        only=set(args.id) if args.id else None,
        force=args.force,
        manifest_path=IMAGES_JSON,
        filename_prefix=IMAGE_PREFIX,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
