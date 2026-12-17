"""Build separate HSK .apkg packages from the validated TSV sources.

Usage:
    python scripts/build_deck.py                      # HSK1, HSK2 and HSK3 packages
    python scripts/build_deck.py --level all          # same as default
    python scripts/build_deck.py --level hsk1         # only HSK 1
    python scripts/build_deck.py --level hsk2         # only HSK 2
    python scripts/build_deck.py --level hsk3         # only HSK 3
    python scripts/build_deck.py --level hsk1 --out dist/other.apkg
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.build import (  # noqa: E402
    DEFAULT_OUTPUT,
    HSK2_DEFAULT_OUTPUT,
    HSK3_DEFAULT_OUTPUT,
    build_deck,
    build_hsk2_deck,
    build_hsk3_deck,
)
from zhongwen_deck.core import (  # noqa: E402
    CARDS_TSV,
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    OFFICIAL_TSV,
)


def _build_one(level: str, args: argparse.Namespace):
    if level == "hsk1":
        return build_deck(
            cards_path=args.cards or CARDS_TSV,
            official_path=args.official or OFFICIAL_TSV,
            output_path=args.out or DEFAULT_OUTPUT,
            run_validation=not args.skip_validation,
            audio=not args.no_audio,
        )
    if level == "hsk3":
        return build_hsk3_deck(
            cards_path=args.cards or HSK3_CARDS_TSV,
            official_path=args.official or HSK3_OFFICIAL_TSV,
            output_path=args.out or HSK3_DEFAULT_OUTPUT,
            run_validation=not args.skip_validation,
            audio=not args.no_audio,
        )
    return build_hsk2_deck(
        cards_path=args.cards or HSK2_CARDS_TSV,
        official_path=args.official or HSK2_OFFICIAL_TSV,
        output_path=args.out or HSK2_DEFAULT_OUTPUT,
        run_validation=not args.skip_validation,
        audio=not args.no_audio,
    )


def _print_result(result) -> None:
    print(f"Package:  {result.output_path}")
    print(f"Deck:     {result.deck_name}")
    print(f"Notes:    {result.note_count}")
    print(f"Cards:    {result.card_count}")
    print(f"Model:    {result.model_id}")
    print(f"Audio:    {result.audio_file_count} file(s)")
    print(f"Images:   {result.image_file_count} file(s)")
    print(f"Size:     {result.output_path.stat().st_size} bytes")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", choices=("hsk1", "hsk2", "hsk3", "all"), default="all")
    parser.add_argument("--cards", type=Path, default=None, help="Defaults to the selected level's TSV")
    parser.add_argument("--official", type=Path, default=None, help="Defaults to the selected level's TSV")
    parser.add_argument("--out", type=Path, default=None, help="Defaults to the selected level's dist path")
    parser.add_argument("--skip-validation", action="store_true", help="Only for debugging; not recommended")
    parser.add_argument("--no-audio", action="store_true", help="Skip TTS audio (word and sentence)")
    args = parser.parse_args()

    if args.level == "all" and (args.cards or args.official or args.out):
        print(
            "ERROR: --cards/--official/--out cannot be combined with --level all",
            file=sys.stderr,
        )
        return 2

    try:
        if args.level == "all":
            results = [build_deck(), build_hsk2_deck(), build_hsk3_deck()]
        else:
            results = [_build_one(args.level, args)]
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for index, result in enumerate(results):
        if index:
            print()
        _print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
