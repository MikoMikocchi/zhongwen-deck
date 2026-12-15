"""Download irasutoya illustrations for the cards into data/images/.

Same mechanism as in the Korean deck: search the unofficial API
https://irasutoya.euiyun.com, keep only an illustration whose title matches the
query with score >= 0.55, download a 400 px PNG.

Usage:
    python scripts/fetch_images.py                # only cards without an image
    python scripts/fetch_images.py --force        # refetch all
    python scripts/fetch_images.py --rank 42 --force
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck import images  # noqa: E402
from zhongwen_deck.core import load_cards  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Refetch cards that already have an image")
    parser.add_argument("--rank", type=int, action="append", help="Only these ranks (repeatable)")
    args = parser.parse_args()

    cards = load_cards()
    words = {c.rank: c.word for c in cards}
    queries = images.load_queries()
    missing = [r for r in words if r not in queries]
    if missing:
        print(f"WARNING: no query for ranks {missing}; they are skipped", file=sys.stderr)

    images.fetch_images(
        queries,
        words,
        only=set(args.rank) if args.rank else None,
        force=args.force,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
