"""Build the trilingual (Japanese + Korean + Chinese) immersion roadmap.

Outputs:
    guides/trilingual-roadmap.svg  (self-contained SVG, illustrations embedded)
    guides/trilingual-roadmap.png  (raster preview, needs resvg-py)

Usage:
    python scripts/build_guide.py
    python scripts/build_guide.py --no-png
    python scripts/build_guide.py --width 3600
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck import guide  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--svg", type=Path, default=guide.GUIDE_SVG, help="output SVG path")
    parser.add_argument("--png", type=Path, default=guide.GUIDE_PNG, help="output PNG path")
    parser.add_argument("--no-png", action="store_true", help="skip PNG rasterisation")
    parser.add_argument("--width", type=int, default=None, help="PNG width in px (default: SVG width)")
    parser.add_argument("--manifest", type=Path, default=guide.GUIDE_IMAGES_MANIFEST,
                        help="guide images manifest")
    args = parser.parse_args()

    info = guide.build_guide(
        output_svg=args.svg,
        output_png=None if args.no_png else args.png,
        manifest_path=args.manifest,
        render_png=not args.no_png,
        png_width=args.width,
    )
    print(f"SVG: {info['svg']} ({info['width']:.0f}x{info['height']:.0f})")
    if info["png"]:
        print(f"PNG: {info['png']}")
    print(f"illustrations available: {info['images']}")
    for r in info["rows"]:
        print(f"  stage {r['stage']}: y={r['y']:.0f}..{r['bottom']:.0f} ({r['bottom'] - r['y']:.0f} px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
