"""Validate data/cards.tsv: source match, strict N+1 closure, highlighting, duplicates.

Exit code 0 = valid, 1 = problems found.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.core import CARDS_TSV, OFFICIAL_TSV  # noqa: E402
from zhongwen_deck.validation import validate  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=Path, default=CARDS_TSV)
    parser.add_argument("--official", type=Path, default=OFFICIAL_TSV)
    parser.add_argument("--draft", action="store_true", help="Allow fewer than 300 cards (authoring mode)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Print all errors, not just the first 40")
    args = parser.parse_args()

    result = validate(args.cards, args.official, draft=args.draft)
    print(f"Official HSK 1 words: {result['official_count']}")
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
