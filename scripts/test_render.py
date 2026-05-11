"""
test_render.py — Smoke test for the Pinterest render pipeline.

Used by Pan Shepherd's weekly `smoke_render_pipeline` test trigger to detect
regressions in render.py / Jinja2 template / Playwright integration before
broken-render pins reach the publish queue.

Usage:
    python3 scripts/test_render.py --fixture etekcity
    python3 scripts/test_render.py --fixture etekcity --keep    # don't delete output

Output:
    Final line is "PASS" or "FAIL: <reason>" — Shepherd matches via `contains PASS`.
    Exit code: 0 on PASS, 1 on FAIL.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from lib.render import render_pin

MIN_PNG_BYTES = 100_000

FIXTURES = {
    "etekcity": {
        "context": {
            "headline": "Etekcity Digital Kitchen Scale",
            "subheadline": "Precise to 1g · 11lb capacity",
            "price": "$13.99",
            "rating": "4.6",
            "review_count": "173,000+",
            "brand": "Etekcity",
            "selling_points": [
                "304 stainless steel surface",
                "Backlit LCD display",
                "Tare function for net weight",
                "5 units (oz, lb, g, mL, fl'oz)",
                "Auto power-off saves battery",
                "Compact size fits any drawer",
            ],
            "badge_text": "Bestseller",
            "cta_text": "Tap to see on Amazon",
        },
        "image": REPO_ROOT / "templates/style_1_budget/sample_product.jpg",
    },
}


def run_fixture(name: str, keep_output: bool = False) -> tuple[bool, str]:
    if name not in FIXTURES:
        return False, f"unknown fixture: {name!r} (available: {list(FIXTURES)})"

    fx = FIXTURES[name]
    template_dir = REPO_ROOT / "templates/style_1_budget"
    if not (template_dir / "template.html").exists():
        return False, f"template missing at {template_dir / 'template.html'}"

    image_path = fx["image"]
    if not image_path.exists():
        return False, f"fixture image missing at {image_path}"

    output_path = REPO_ROOT / "data" / "smoke" / f"test_render_{name}_{int(time.time())}.png"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        render_pin(
            template_dir=template_dir,
            context=fx["context"],
            output_path=output_path,
            product_image_path=image_path,
        )
    except Exception as e:
        return False, f"render_pin raised: {type(e).__name__}: {e}"

    if not output_path.exists():
        return False, f"render_pin completed but no PNG at {output_path}"

    size = output_path.stat().st_size
    if size < MIN_PNG_BYTES:
        if not keep_output:
            output_path.unlink(missing_ok=True)
        return False, f"PNG too small: {size} bytes < {MIN_PNG_BYTES} (likely blank/incomplete render)"

    # PNG magic byte check (basic sanity)
    with output_path.open("rb") as f:
        magic = f.read(8)
    if magic != b"\x89PNG\r\n\x1a\n":
        if not keep_output:
            output_path.unlink(missing_ok=True)
        return False, f"output is not a valid PNG (magic={magic!r})"

    if not keep_output:
        output_path.unlink(missing_ok=True)
        # also remove sibling .html
        html_path = output_path.with_suffix(".html")
        if html_path.exists():
            html_path.unlink()

    return True, f"render ok ({size:,} bytes)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", default="etekcity", help="fixture name from FIXTURES dict")
    ap.add_argument("--keep", action="store_true", help="keep output PNG (don't delete after pass)")
    args = ap.parse_args()

    ok, msg = run_fixture(args.fixture, keep_output=args.keep)
    if ok:
        print(f"PASS — fixture={args.fixture!r}: {msg}")
        sys.exit(0)
    else:
        print(f"FAIL — fixture={args.fixture!r}: {msg}")
        sys.exit(1)


if __name__ == "__main__":
    main()
