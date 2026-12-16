"""Build HSK .apkg packages from the validated TSV sources.

Usage:
    python scripts/build_deck.py                      # combined 中文 deck (default)
    python scripts/build_deck.py --level all          # same as default
    python scripts/build_deck.py --level hsk1         # standalone HSK 1 only
    python scripts/build_deck.py --level hsk2         # standalone HSK 2 only
    python scripts/build_deck.py --level hsk3         # standalone HSK 3 only
    python scripts/build_deck.py --out dist/other.apkg
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.build import (  # noqa: E402
    COMBINED_OUTPUT,
    DEFAULT_OUTPUT,
    HSK2_DEFAULT_OUTPUT,
    HSK3_DEFAULT_OUTPUT,
    build_combined_deck,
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

    if args.level == "all" and (args.cards or args.official):
        print("ERROR: --cards/--official cannot be combined with --level all", file=sys.stderr)
        return 2

    try:
        if args.level == "all":
            combined = build_combined_deck(
                output_path=args.out or COMBINED_OUTPUT,
                run_validation=not args.skip_validation,
                audio=not args.no_audio,
            )
        else:
            result = _build_one(args.level, args)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.level == "all":
        print(f"Package:  {combined.output_path}")
        print(f"Deck:     {combined.deck_name}")
        print(f"Subdecks: {', '.join(combined.subdeck_names)}")
        print(f"Notes:    {combined.note_count}")
        print(f"Cards:    {combined.card_count}")
        print(f"Models:   {', '.join(str(m) for m in combined.model_ids)}")
        print(f"Audio:    {combined.audio_file_count} file(s)")
        print(f"Images:   {combined.image_file_count} file(s)")
        print(f"Size:     {combined.output_path.stat().st_size} bytes")
    else:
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
