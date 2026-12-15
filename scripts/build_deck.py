"""Build dist/中文-HSK1词汇.apkg from data/cards.tsv.

Usage:
    python scripts/build_deck.py
    python scripts/build_deck.py --out dist/other.apkg
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.build import DEFAULT_OUTPUT, build_deck  # noqa: E402
from zhongwen_deck.core import CARDS_TSV, OFFICIAL_TSV  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=Path, default=CARDS_TSV)
    parser.add_argument("--official", type=Path, default=OFFICIAL_TSV)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--skip-validation", action="store_true", help="Only for debugging; not recommended")
    parser.add_argument("--no-audio", action="store_true", help="Skip TTS audio (word and sentence)")
    args = parser.parse_args()

    try:
        result = build_deck(
            cards_path=args.cards,
            official_path=args.official,
            output_path=args.out,
            run_validation=not args.skip_validation,
            audio=not args.no_audio,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Package:  {result.output_path}")
    print(f"Deck:     {result.deck_name} -> {result.subdeck_name}")
    print(f"Notes:    {result.note_count}")
    print(f"Cards:    {result.card_count}")
    print(f"Audio:    {result.audio_file_count} file(s)")
    print(f"Images:   {result.image_file_count} file(s)")
    print(f"Size:     {result.output_path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
