"""
Smoke-test: render each active motion template against 5 diverse products and
assert no PoC-residue or board-mismatch leaks through.

Catches the family of bugs documented in
feedback_audit_template_hardcoded_before_widening_pool.md:
- "Etekcity-scale" PoC residue (2026-05-13 incident)
- "Kitchen Finds" on home_diy product (2026-05-15 incident)
- generic editorial voice that doesn't describe the product
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jinja2 import Environment, FileSystemLoader, select_autoescape  # noqa: E402

from lib.copy_gen import generate_copy, TEMPLATE_VOICES  # noqa: E402

# Diverse product set covering both boards and several product types.
TEST_PRODUCTS = [
    # kitchen-board products
    {
        "asin": "B0CTK6BVMW",
        "slug": "yeti-rambler-20oz",
        "title": "YETI Rambler 20 oz Stainless Steel Vacuum Insulated Tumbler with MagSlider Lid",
        "brand": "YETI",
        "board": "kitchen",
        "features": ["Stainless steel", "Vacuum insulated", "Sweat-free", "Dishwasher safe"],
        "rating": 4.8, "review_count": 92847, "price": 35.0,
    },
    {
        "asin": "B0B2P4P2R4",
        "slug": "socomi-pink-cheesecloth",
        "title": "Socomi Pink Cheesecloth Table Runner Summer Boho Rustic Gauze Dusty Pink Farmhouse",
        "brand": "Socomi",
        "board": "kitchen",
        "features": ["Cotton gauze", "2-pack", "Boho farmhouse", "Machine washable"],
        "rating": 4.8, "review_count": 6794, "price": 18.99,
    },
    {
        "asin": "B07GLYDNS9",
        "slug": "reynolds-parchment",
        "title": "Reynolds Kitchens Unbleached Parchment Paper Roll, Non Stick, 60 sq ft",
        "brand": "Reynolds Kitchens",
        "board": "kitchen",
        "features": ["Non-stick", "Unbleached", "60 sq ft", "Oven safe to 425F"],
        "rating": 4.7, "review_count": 41250, "price": 7.99,
    },
    # home_diy-board products — these are the ones that previously had
    # "Kitchen Finds" masthead bleed-through.
    {
        "asin": "B08N5K9N6P",
        "slug": "ring-battery-doorbell",
        "title": "Ring Battery Doorbell, Home or business security with Head-to-toe HD view",
        "brand": "Ring",
        "board": "home_diy",
        "features": ["1080p HD video", "Two-way talk", "Battery powered", "Motion zones"],
        "rating": 4.4, "review_count": 12500, "price": 99.99,
    },
    {
        "asin": "B07X8KP4Q3",
        "slug": "filterbuy-air-filter",
        "title": "Filterbuy 20x20x1 Air Filter MERV 8 Essential Dust & Allergy Defense",
        "brand": "Filterbuy",
        "board": "home_diy",
        "features": ["MERV 8 rating", "Allergen reduction", "Dust capture", "1-inch depth"],
        "rating": 4.7, "review_count": 31000, "price": 24.99,
    },
]

# Substrings that, if present in rendered HTML, indicate a literal that should
# have been a {{ var }}. Detects past mistakes returning.
KNOWN_RESIDUE_PATTERNS = [
    # 2026-05-13 incident — Etekcity-scale PoC residue
    re.compile(r"\betekcity\b", re.I),
    re.compile(r"\b5\s*kg\b", re.I),
    re.compile(r"\bdigital\s+kitchen\s+scale\b", re.I),
    re.compile(r"five\s+kilogram", re.I),
    re.compile(r"stainless\s+obsession", re.I),
    # 2026-05-15 incident — generic editorial bleeding across products
    re.compile(r"an\s+honest\s+little\s+find", re.I),
    re.compile(r"you\s+don'?t\s+think\s+about\s+it", re.I),
    re.compile(r"the\s+find\s+we\s+kept\s+coming\s+back\s+to", re.I),
    re.compile(r"the\s+scale\s+we\s+kept", re.I),
    re.compile(r"the\s+five\s+kilogram\s+question", re.I),
    # Fabricated-claim residue (m9 / m10)
    re.compile(r"FLASH\s+SALE\s+ENDS\s+IN", re.I),
    re.compile(r"1[-\s]year\s+warranty", re.I),
    re.compile(r"READY\s+STOCK", re.I),
    re.compile(r"FREE\s+SHIPPING", re.I),
    re.compile(r"5\s+UNITS", re.I),
    re.compile(r"7[-\s]DAY\s+RETURN", re.I),
]

# Board-mismatch rules: for each board, masthead categories that MUST NOT appear.
BOARD_MISMATCH = {
    "kitchen":  [re.compile(r"Tool\s+Drawer", re.I), re.compile(r"The\s+Workshop", re.I)],
    "home_diy": [re.compile(r"Kitchen\s+Finds", re.I), re.compile(r"Test\s+Kitchen", re.I),
                 re.compile(r"The\s+Pantry", re.I), re.compile(r"Counter\s+Notes", re.I)],
}

TEMPLATES_DIR = ROOT / "templates" / "motion"
ACTIVE_TEMPLATES = list(TEMPLATE_VOICES.keys())


def _render_template_html(template_name: str, product: dict) -> str:
    """Render index.html with copy_gen context. Returns the rendered HTML string."""
    template_dir = TEMPLATES_DIR / template_name
    if not template_dir.exists():
        raise FileNotFoundError(f"Template dir missing: {template_dir}")
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    tmpl = env.get_template("index.html")
    context = generate_copy(product, template_name, product.get("board", ""))
    return tmpl.render(**context)


def test_no_known_residue_across_all_combos():
    """Every (template, product) combo must not contain known-bad literals."""
    failures = []
    for tmpl in ACTIVE_TEMPLATES:
        for product in TEST_PRODUCTS:
            html = _render_template_html(tmpl, product)
            for pat in KNOWN_RESIDUE_PATTERNS:
                if pat.search(html):
                    failures.append(
                        f"  [{tmpl}] × {product['slug']!r}: matched {pat.pattern!r}"
                    )
    assert not failures, (
        "Known bad-literal residue found in rendered output:\n" + "\n".join(failures)
    )


def test_no_board_masthead_mismatch():
    """Kitchen board never gets home_diy mastheads (and vice-versa)."""
    failures = []
    for tmpl in ACTIVE_TEMPLATES:
        for product in TEST_PRODUCTS:
            board = product.get("board", "")
            bad_patterns = BOARD_MISMATCH.get(board, [])
            html = _render_template_html(tmpl, product)
            for pat in bad_patterns:
                if pat.search(html):
                    failures.append(
                        f"  [{tmpl}] × {product['slug']!r} (board={board}): "
                        f"matched OFF-BOARD masthead {pat.pattern!r}"
                    )
    assert not failures, (
        "Board-mismatch masthead leak:\n" + "\n".join(failures)
    )


def test_product_referenced_in_render():
    """Each rendered HTML must contain a recognizable product-name token
    somewhere — visible text, alt attribute, or aria-label. Catches the case
    where the product is totally absent from the pin (only the photo carries
    identity).
    """
    failures = []
    for tmpl in ACTIVE_TEMPLATES:
        for product in TEST_PRODUCTS:
            html = _render_template_html(tmpl, product)
            # Lowercase the entire HTML — includes attribute values + visible text
            html_low = html.lower()
            brand = product.get("brand", "").lower()
            title_tokens = [
                t.lower().strip(".,;:")
                for t in product["title"].split()
                if len(t) > 3
            ][:8]
            if brand and brand in html_low:
                continue
            if any(t in html_low for t in title_tokens):
                continue
            failures.append(
                f"  [{tmpl}] × {product['slug']!r}: rendered HTML mentions neither "
                f"brand {brand!r} nor any title token {title_tokens}"
            )
    assert not failures, (
        "Product not referenced anywhere in rendered HTML:\n" + "\n".join(failures)
    )


if __name__ == "__main__":
    # Run as a script for quick CLI feedback (pytest also picks these up).
    try:
        test_no_known_residue_across_all_combos()
        print("[OK] no known residue")
        test_no_board_masthead_mismatch()
        print("[OK] no board mismatch")
        test_product_referenced_in_render()
        print("[OK] product referenced in every render")
        print(f"\nAll smoke tests passed. {len(ACTIVE_TEMPLATES)} templates × "
              f"{len(TEST_PRODUCTS)} products = "
              f"{len(ACTIVE_TEMPLATES) * len(TEST_PRODUCTS)} combos.")
    except AssertionError as e:
        print("[FAIL]", e)
        sys.exit(1)
