"""Validate the deck TSV: source match, strict N+1 closure, highlighting, duplicates.

Usage:
    python scripts/validate_deck.py                # HSK 1 (default)
    python scripts/validate_deck.py --level hsk2
    python scripts/validate_deck.py --level hsk3

Exit code 0 = valid, 1 = problems found.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.core import (  # noqa: E402
    CARDS_TSV,
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    OFFICIAL_TSV,
)
from zhongwen_deck.validation import validate, validate_hsk2, validate_hsk3  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", choices=("hsk1", "hsk2", "hsk3"), default="hsk1")
    parser.add_argument("--cards", type=Path, default=None, help="Defaults to the selected level's TSV")
    parser.add_argument("--official", type=Path, default=None, help="Defaults to the selected level's TSV")
    parser.add_argument("--draft", action="store_true", help="Allow fewer cards (authoring mode)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Print all errors, not just the first 40")
    args = parser.parse_args()

    if args.level == "hsk3":
        result = validate_hsk3(
            args.cards or HSK3_CARDS_TSV,
            args.official or HSK3_OFFICIAL_TSV,
            draft=args.draft,
        )
        label = "HSK 3"
    elif args.level == "hsk2":
        result = validate_hsk2(
            args.cards or HSK2_CARDS_TSV,
            args.official or HSK2_OFFICIAL_TSV,
            draft=args.draft,
        )
        label = "HSK 2"
    else:
        result = validate(
            args.cards or CARDS_TSV,
            args.official or OFFICIAL_TSV,
            draft=args.draft,
        )
        label = "HSK 1"

    print(f"Official {label} words: {result['official_count']}")
    print(f"Cards in deck:        {result['card_count']}")
    if result["missing"]:
        print(f"Missing words ({len(result['missing'])}): {', '.join(result['missing'])}")
    print("Metrics:", {k: v for k, v in result["metrics"].items() if k != "sentence_lengths"})
    for w in result["warnings"]:
        print(f"WARNING: {w}")
    errors = result["errors"]
    if errors:
        print(f"\n{len(errors)} ERROR(S):")
        for e in errors[: None if args.verbose else 40]:
            print(f"  - {e}")
        if len(errors) > 40 and not args.verbose:
            print(f"  ... and {len(errors) - 40} more (use --verbose)")
        return 1
    print("\nOK: all checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
