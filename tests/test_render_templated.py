"""Smoke test: render template.html with sample context → PNG."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from lib.render import render_pin

TEMPLATE_DIR = REPO / "templates" / "style_1_budget"
OUTPUT = REPO / "tests" / "output_templated.png"
PRODUCT_IMAGE = TEMPLATE_DIR / "sample_product.jpg"

context = {
    "category": "Kitchen Finds",
    "headline_top": "PERFECT RICE",
    "headline_bottom": "IN 20 MINUTES",
    "subtitle_prefix": "Top pick on",
    "rating": "4.4",
    "review_count_formatted": "46,919+",
    "badge_line1": "BEST",
    "badge_line2": "UNDER $30",
    "product_title": "Dash Mini Ceramic Rice Cooker",
    "selling_points": [
        "2-Cup Capacity",
        "Keep Warm Mode",
        "One-Touch Cook",
        "Nonstick Pot",
        "Recipe Book Included",
        "Compact Design",
    ],
    "price_label": "Only",
    "price_dollars": "26",
    "price_cents": "70",
    "cta_text": "SHOP NOW",
}

out = render_pin(TEMPLATE_DIR, context, OUTPUT, product_image_path=PRODUCT_IMAGE)
print(f"Rendered: {out}")
