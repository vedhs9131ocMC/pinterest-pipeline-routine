"""
copy_gen.py — product-aware copy generation for motion templates.

Replaces hardcoded literals in template HTML with per-product, per-template,
per-board copy. Deterministic per (asin, template_name) so re-renders are stable.

Architecture: templates are pure structure (layout/style/animation). EVERY visible
string in a template MUST come from this module's `generate_copy()` output.

Two-layer generation (today: layer 2 only; LLM is an extension point):
  Layer 1 (LLM, optional)  - if GEMINI_API_KEY set, sends product + voice brief
                             to Gemini 2.5 Flash, returns fresh per-pin copy.
                             Currently UNIMPLEMENTED — interface placeholder.
  Layer 2 (heuristic)      - smart product-title parser + per-voice variant pool.
                             Variants seeded by ASIN so the same product always
                             gets the same copy across re-renders. Pool diversity
                             keeps consecutive pins from sharing the same line.

See feedback_audit_template_hardcoded_before_widening_pool.md for the rule:
ZERO literal text nodes in templates. Any visible string = {{ jinja_var }}
sourced from this module.
"""
from __future__ import annotations

import hashlib
import os
import random
import re
from dataclasses import dataclass
from typing import Any

# ───────────────────────────────────────────────────────────────────────────
# Template -> voice mapping
# ───────────────────────────────────────────────────────────────────────────

TEMPLATE_VOICES: dict[str, str] = {
    "m1-kraft-editorial":  "editorial_warm",
    "m4-glass-dark":       "glass_dark",
    "m5-magazine":         "editorial_cool",
    "m6-kraft-botanical":  "editorial_warm",
    "m8-risograph":        "risograph",
    "m9-shopee":           "shopee",
    "m10-anime-cute":      "anime_cute",
}

# ───────────────────────────────────────────────────────────────────────────
# Stop-word lists for product-name parsing
# ───────────────────────────────────────────────────────────────────────────

_SIZE_UNIT_TOKENS = {
    "oz", "lb", "lbs", "kg", "g", "ml", "l", "ltr", "qt", "gal", "fl",
    "in", "inch", "inches", "cm", "mm", "ft", "yd", "pcs", "pack", "ct",
    "count", "piece", "pieces",
}

# Tokens that hint we've passed the product-noun phrase (cut here)
_CUT_TOKENS = {
    "with", "for", "by", "featuring", "including", "to", "fits", "compatible",
    "non", "anti", "easy", "perfect", "great", "premium", "high",
}

# Marketing fluff often appearing AFTER the product noun
_DROP_TOKENS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "at", "&", "+", "/",
    "premium", "professional", "deluxe", "classic", "essential",
    "best", "top", "ultimate", "perfect", "ideal", "merv",
}

# Color tokens — strip from product-name when they're not the brand
_COLOR_TOKENS = {
    "red", "orange", "yellow", "green", "blue", "purple", "pink", "black",
    "white", "gray", "grey", "brown", "beige", "ivory", "cream", "navy",
    "silver", "gold", "rose", "teal", "mint", "coral", "lavender", "khaki",
    "tan", "burgundy", "olive", "maroon",
}

# Material/attribute tokens worth keeping in product-name (signal product type)
_KEEP_DESCRIPTORS = {
    "stainless", "steel", "cast", "iron", "ceramic", "glass", "wooden",
    "wood", "bamboo", "silicone", "leather", "cotton", "linen", "cheesecloth",
    "gauze", "wool", "fleece", "rubber", "plastic", "fiber", "carbon",
    "titanium", "copper", "brass", "aluminum", "marble", "granite",
    "magnetic", "digital", "analog", "wireless", "battery", "rechargeable",
    "portable", "foldable", "collapsible", "adjustable", "reversible",
    "insulated", "vacuum", "non-stick", "nonstick", "waterproof", "weatherproof",
    "leakproof", "spill-proof", "shatterproof",
}


# ───────────────────────────────────────────────────────────────────────────
# Product parsing
# ───────────────────────────────────────────────────────────────────────────

def _split_at_cut(title: str) -> str:
    """Truncate title at the first major delimiter that ends product-noun phrase."""
    # comma / paren / dash-spaces / em-dash
    title = re.split(r"[,()]|\s+[-–—]\s+", title, maxsplit=1)[0]
    # word-cut markers (with / for / by / etc.)
    pattern = r"\s+(?:" + "|".join(_CUT_TOKENS) + r")\s+"
    title = re.split(pattern, title, maxsplit=1, flags=re.IGNORECASE)[0]
    return title.strip()


def _is_size_token(tok: str) -> bool:
    """e.g. '20', '20oz', '5kg', '32oz', '40-oz', '20x20x1', '8x10' (dimensions)."""
    if re.match(r"^\d+(\.\d+)?[-/]?[a-zA-Z]*$", tok):
        return True
    if re.match(r"^\d+x\d+(x\d+)?$", tok.lower()):
        return True
    return tok.lower() in _SIZE_UNIT_TOKENS


def parse_product_name(title: str, brand_hint: str = "") -> tuple[str, str]:
    """
    Extract (brand, product_short_name) from a noisy Amazon title.

    Examples:
      "Socomi Pink Cheesecloth Table Runner Summer Boho Rustic Gauze..."
        -> ("Socomi", "Cheesecloth Table Runner")
      "YETI Rambler 20 oz Stainless Steel Vacuum Insulated Tumbler..."
        -> ("YETI", "Rambler Stainless Tumbler")
      "Ring Battery Doorbell, Home or business security..."
        -> ("Ring", "Battery Doorbell")
      "Reynolds Kitchens Unbleached Parchment Paper Roll, Non Stick"
        -> ("Reynolds Kitchens", "Parchment Paper Roll")
      "KitchenAid Classic Multifunction Can Opener and Bottle Opener..."
        -> ("KitchenAid", "Can Opener")

    Strategy: cut at delimiters, strip sizes/colors/fluff, keep brand + core noun phrase.
    """
    if not title:
        return ("", "")

    head = _split_at_cut(title)
    tokens = head.split()
    if not tokens:
        return ("", "")

    # Brand: prefer hint if it's a prefix of title
    brand_tokens: list[str] = []
    rest_tokens: list[str] = list(tokens)
    if brand_hint:
        hint_tokens = brand_hint.split()
        if [t.lower() for t in rest_tokens[: len(hint_tokens)]] == [
            t.lower() for t in hint_tokens
        ]:
            brand_tokens = rest_tokens[: len(hint_tokens)]
            rest_tokens = rest_tokens[len(hint_tokens):]
    if not brand_tokens:
        # Without a brand_hint, just take the first token as brand. Extending to 2
        # tokens by heuristic over-extends ("OEAGO Gifts", "Stanley Quencher"
        # eat product-area nouns into brand). If the brand is multi-word, the
        # scraper should fill brand_hint.
        brand_tokens = [rest_tokens.pop(0)]

    brand = " ".join(brand_tokens)

    # Filter rest: drop sizes, colors, fluff. Keep descriptors that signal product type.
    cleaned: list[str] = []
    for tok in rest_tokens:
        low = tok.lower().strip(".,;:")
        if not low:
            continue
        if _is_size_token(tok):
            continue
        if low in _COLOR_TOKENS:
            continue
        if low in _DROP_TOKENS:
            continue
        cleaned.append(tok)

    # Take up to 6 tokens — long enough to keep "<descriptor>+ trailing noun" intact
    # (e.g. "Insulated Stainless Steel Water Bottle"), short enough to stay scannable.
    product_name = " ".join(cleaned[:6])

    # Last-resort fallbacks
    if not product_name:
        product_name = " ".join(rest_tokens[:3]) or brand
    if not brand:
        brand = tokens[0]

    return (brand, product_name)


def _extract_size_label(title: str) -> str:
    """Existing logic — kept here so motion_render can drop its own copy."""
    title_low = title.lower()
    for pat in [
        r"\b(\d+\.?\d*)\s*(kg|lb|oz|g|ml|l)\b",
        r"\b(\d+\.?\d*)[-\s]?(inch|in|\")\b",
        r"\b(\d+\.?\d*)\s*(qt|gal|fl\s?oz|cup)\b",
        r"\b(\d+\s?w)\b",
    ]:
        m = re.search(pat, title_low)
        if m:
            return m.group(0).replace(" ", "").upper().replace('"', "IN")
    m = re.search(r"\b(\d+)\b", title)
    return m.group(0) if m else "TOP"


def _compose_subline(product: dict[str, Any], short_name: str) -> str:
    """Build a product subline from features. Falls back to descriptor heuristic."""
    feats = product.get("features") or []
    feats = [f.strip().rstrip(".") for f in feats if isinstance(f, str) and f.strip()]
    if not feats:
        return f"daily-use {short_name.lower()}".strip() if short_name else "daily-use pick"
    # Take first 2 features lower-cased, short
    subs = []
    for f in feats[:2]:
        if len(f) > 40:
            f = f[:40].rsplit(" ", 1)[0]
        subs.append(f.lower())
    return " · ".join(subs)


# ───────────────────────────────────────────────────────────────────────────
# Variant pools — per-voice, per-board copy library
# Every visible string in any template comes from here.
# Pools are intentionally large (20–40 entries) to keep consecutive pins distinct.
# ───────────────────────────────────────────────────────────────────────────

_HEADLINE_POOLS: dict[str, list[dict[str, str]]] = {
    "editorial_warm": [
        {"l1": "The find",       "l2": "we kept",        "l3": "reaching for.",     "emph": "1"},
        {"l1": "An honest",      "l2": "little",         "l3": "object.",           "emph": "2"},
        {"l1": "Quietly",        "l2": "useful",         "l3": "every day.",        "emph": "1"},
        {"l1": "Worth",          "l2": "every",          "l3": "drawer slot.",      "emph": "0"},
        {"l1": "The small",      "l2": "thing",          "l3": "that earns it.",    "emph": "1"},
        {"l1": "Made",           "l2": "to be",          "l3": "used.",             "emph": "2"},
        {"l1": "The kind",       "l2": "you'll",         "l3": "actually use.",     "emph": "2"},
        {"l1": "Built",          "l2": "for the",        "l3": "everyday.",         "emph": "2"},
        {"l1": "A keeper",       "l2": "in the",         "l3": "best way.",         "emph": "0"},
        {"l1": "Small",          "l2": "object,",        "l3": "real upgrade.",     "emph": "2"},
        {"l1": "The piece",      "l2": "that just",      "l3": "stays useful.",     "emph": "0"},
        {"l1": "The kind",       "l2": "of small",       "l3": "that adds up.",     "emph": "2"},
        {"l1": "The fix",        "l2": "you didn't",     "l3": "know you needed.",  "emph": "0"},
        {"l1": "Reliable",       "l2": "in the",         "l3": "boring best way.",  "emph": "0"},
        {"l1": "The pick",       "l2": "we kept",        "l3": "coming back to.",   "emph": "0"},
        {"l1": "Useful",         "l2": "without",        "l3": "trying.",           "emph": "0"},
        {"l1": "The little",     "l2": "thing that",     "l3": "earns its slot.",   "emph": "0"},
        {"l1": "Honest",         "l2": "object,",        "l3": "real use.",         "emph": "0"},
        {"l1": "The kind",       "l2": "that just",      "l3": "works.",            "emph": "2"},
        {"l1": "Sturdy.",        "l2": "Quiet.",         "l3": "Useful.",           "emph": "2"},
    ],
    "editorial_cool": [
        {"l1": "An honest",      "l2": "little",         "l3": "find.",             "emph": "2"},
        {"l1": "The Editor",     "l2": "keeps this",     "l3": "in reach.",         "emph": "0"},
        {"l1": "Small",          "l2": "thing,",         "l3": "long use.",         "emph": "2"},
        {"l1": "Quiet",          "l2": "but",            "l3": "essential.",        "emph": "2"},
        {"l1": "The kind",       "l2": "of pick",        "l3": "that lasts.",       "emph": "2"},
        {"l1": "A object",       "l2": "you keep",       "l3": "noticing.",         "emph": "0"},
        {"l1": "The detail",     "l2": "we kept",        "l3": "thinking about.",   "emph": "0"},
        {"l1": "Worth",          "l2": "the small",      "l3": "spend.",            "emph": "2"},
        {"l1": "Small",          "l2": "but",            "l3": "remembered.",       "emph": "2"},
        {"l1": "A piece",        "l2": "that earns",     "l3": "its shelf.",        "emph": "1"},
        {"l1": "Object",         "l2": "of",             "l3": "daily use.",        "emph": "0"},
        {"l1": "The kind",       "l2": "of thing",       "l3": "you reach for.",    "emph": "2"},
        {"l1": "Useful,",        "l2": "quietly",        "l3": "essential.",        "emph": "2"},
        {"l1": "The small",      "l2": "fix that",       "l3": "actually works.",   "emph": "1"},
        {"l1": "We tried",       "l2": "a lot.",         "l3": "Kept this.",        "emph": "2"},
        {"l1": "An everyday",    "l2": "kind of",        "l3": "win.",              "emph": "2"},
        {"l1": "The pick",       "l2": "that",           "l3": "stuck around.",     "emph": "2"},
        {"l1": "Plain",          "l2": "good,",          "l3": "every day.",        "emph": "0"},
        {"l1": "Honest",         "l2": "small",          "l3": "upgrade.",          "emph": "2"},
        {"l1": "Bought once.",   "l2": "Used",           "l3": "every week.",       "emph": "2"},
    ],
    "glass_dark": [
        {"l1": "EDITOR'S",       "l2": "",               "l3": "PICK.",             "emph": "2"},
        {"l1": "TOP",            "l2": "",               "l3": "PICK.",             "emph": "2"},
        {"l1": "STAFF",          "l2": "",               "l3": "PICK.",             "emph": "2"},
        {"l1": "WELL",           "l2": "",               "l3": "MADE.",             "emph": "2"},
        {"l1": "REAL",           "l2": "",               "l3": "DEAL.",             "emph": "2"},
        {"l1": "BUY",            "l2": "",               "l3": "ONCE.",             "emph": "2"},
        {"l1": "QUIET",          "l2": "",               "l3": "WIN.",              "emph": "2"},
        {"l1": "DAILY",          "l2": "",               "l3": "USE.",              "emph": "2"},
        {"l1": "JUST",           "l2": "",               "l3": "WORKS.",            "emph": "2"},
        {"l1": "WORTH",          "l2": "",               "l3": "IT.",               "emph": "2"},
        {"l1": "SMART",          "l2": "",               "l3": "PICK.",             "emph": "2"},
        {"l1": "REAL",           "l2": "",               "l3": "UPGRADE.",          "emph": "2"},
    ],
    "risograph": [
        {"l1": "Made",           "l2": "to be",          "l3": "used",              "emph": "2"},
        {"l1": "Built",          "l2": "to",             "l3": "last",              "emph": "2"},
        {"l1": "Use",            "l2": "it",             "l3": "daily",             "emph": "2"},
        {"l1": "Reach",          "l2": "for",            "l3": "it",                "emph": "2"},
        {"l1": "Buy",            "l2": "once,",          "l3": "use forever",       "emph": "2"},
        {"l1": "The",            "l2": "useful",         "l3": "kind",              "emph": "2"},
        {"l1": "Plain",          "l2": "good",           "l3": "stuff",             "emph": "2"},
        {"l1": "Small",          "l2": "but",            "l3": "essential",         "emph": "2"},
        {"l1": "Get",            "l2": "the",            "l3": "right one",         "emph": "2"},
        {"l1": "Honest",         "l2": "object,",        "l3": "real use",          "emph": "2"},
        {"l1": "Stop",           "l2": "settling",       "l3": "for less",          "emph": "2"},
        {"l1": "Earns",          "l2": "its",            "l3": "shelf",             "emph": "2"},
    ],
    "shopee": [
        {"l1": "TOP",            "l2": "",               "l3": "PICK",              "emph": "0"},
        {"l1": "BEST",           "l2": "",               "l3": "SELLER",            "emph": "0"},
        {"l1": "STAFF",          "l2": "",               "l3": "PICK",              "emph": "0"},
        {"l1": "TRENDING",       "l2": "",               "l3": "NOW",               "emph": "0"},
        {"l1": "MUST",           "l2": "",               "l3": "HAVE",              "emph": "0"},
    ],
    "anime_cute": [
        {"l1": "so kawaii",      "l2": "so cute",        "l3": "♥",                 "emph": "1"},
        {"l1": "so cute",        "l2": "so good",        "l3": "♥",                 "emph": "1"},
        {"l1": "small joy",      "l2": "big love",       "l3": "♥",                 "emph": "1"},
        {"l1": "everyday",       "l2": "magic",          "l3": "♥",                 "emph": "1"},
        {"l1": "tiny but",       "l2": "mighty",         "l3": "♥",                 "emph": "1"},
        {"l1": "little fav",     "l2": "big use",        "l3": "♥",                 "emph": "1"},
    ],
}

_PULL_QUOTE_POOLS: dict[str, list[tuple[str, str]]] = {
    # (quote, attribution)
    "editorial_warm": [
        ("You stop noticing it — it just works.",                       "— A daily-use note"),
        ("Small object, real difference.",                              "— Tested for weeks"),
        ("The kind of thing you wonder why you waited on.",             "— A reader, verified"),
        ("Quiet. Useful. Hard to overrate.",                            "— Editor's note"),
        ("It earns its spot and doesn't move.",                         "— A daily-use note"),
        ("You'll forget you used to live without it.",                  "— A reader, verified"),
        ("Plain good. That's the whole review.",                        "— Editor's note"),
        ("One of those quiet upgrades you make once.",                  "— Tested for weeks"),
        ("It just sits there, doing its job.",                          "— A daily-use note"),
        ("Doesn't try to be cute. Just is good.",                       "— Editor's note"),
    ],
    "editorial_cool": [
        ("You don't think about it — it just works, every time.",       "— A reader, verified"),
        ("Boring in the best possible way.",                            "— Editor's note"),
        ("Less object, more habit.",                                    "— A daily-use note"),
        ("Used it for a month. Kept using it.",                         "— Tested at home"),
        ("The kind of pick you stop second-guessing.",                  "— Editor's note"),
        ("Small thing. Real life.",                                     "— A reader, verified"),
        ("It quietly raises the floor.",                                "— Editor's note"),
        ("Stays where I put it. Works when I need it.",                 "— A daily-use note"),
        ("Reaches the bar without showing off.",                        "— Editor's note"),
        ("After a month, I forgot it was new.",                         "— Tested at home"),
    ],
    "glass_dark": [
        ("Quiet flex. Daily flex.",                                      "— Editor's note"),
        ("Pays you back in tiny moments.",                               "— Tested for weeks"),
        ("The kind of buy that doesn't need a sale.",                    "— Editor's note"),
    ],
    "risograph": [
        ("plain good, every day",                                        "tested for weeks"),
        ("small object, big use",                                        "real review"),
        ("buy once, use forever",                                        "editor's note"),
    ],
    "shopee": [
        ("don't sleep on this",                                          "trending"),
        ("real review, real use",                                        "tested"),
    ],
    "anime_cute": [
        ("smol but mighty ♥",                                            "loved daily"),
        ("100% would reach for again ♥",                                 "verified cute"),
        ("just makes me happy ♥",                                        "real note"),
    ],
}

_TAGLINE_POOLS: dict[str, list[str]] = {
    "editorial_warm":  ["The Editor's Question", "Worth the Slot", "Quiet Standout", "The Object", "Daily Use"],
    "editorial_cool":  ["The Editor's Question", "Habit, Not Object", "The Slow Pick", "Small Upgrade"],
    "glass_dark":      ["EDITOR'S CHOICE", "DAILY DRIVER", "TOP PICK", "STAFF PICK"],
    "risograph":       ["★ Editor Pick ★", "★ Daily Driver ★", "★ Real Use ★"],
    "shopee":          ["★ Top Pick ★", "★ Best Seller ★"],
    "anime_cute":      ["~ Pinterest Pick ~", "~ Daily Cute ~", "~ Tiny Fav ~"],
}

_PULL_QUOTE_LIVES_AS_HANDWRITTEN_POOLS: dict[str, list[str]] = {
    "editorial_warm": [
        "small wins, daily joys",
        "the little stuff matters",
        "small thing, real use",
        "use it, love it",
        "quietly essential",
        "a daily kind of good",
        "the kind that stays",
    ],
    "editorial_cool": [
        "small object, slow love",
        "use it every day",
        "the boring kind of good",
    ],
    "glass_dark":  ["real upgrade", "quiet flex", "daily driver"],
    "risograph":   ["real use", "buy once", "use forever"],
    "shopee":      ["go go go", "limited stock"],
    "anime_cute":  ["♥ smol love ♥", "♥ daily cute ♥"],
}

_CTA_PRIMARY_POOLS: dict[str, list[str]] = {
    "editorial_warm":  ["Take it home", "Reach for it", "Add to drawer", "Get the right one", "Worth the click"],
    "editorial_cool":  ["Take it home", "Add to cart", "Reach for it", "Make the swap"],
    "glass_dark":      ["SHOP", "ADD TO CART", "GET ONE", "TAKE IT"],
    "risograph":       ["SHOP NOW", "GRAB ONE", "GET IT", "BUY IT"],
    "shopee":          ["BUY NOW", "SHOP NOW", "GRAB IT", "ADD TO CART"],
    "anime_cute":      ["SHOP IT! ♥", "GRAB IT! ♥", "TAKE IT HOME ♥"],
}

_CTA_SECONDARY_POOLS: dict[str, list[str]] = {
    "editorial_warm":  ["on amazon · tap pin", "tap pin → amazon", "amazon · tap to open"],
    "editorial_cool":  ["on amazon", "tap pin → amazon", "amazon · today"],
    "glass_dark":      ["AMAZON · TAP PIN", "ON AMAZON"],
    "risograph":       ["amazon · tap pin", "on amazon · tap pin"],
    "shopee":          ["ON AMAZON · TAP PIN", "AMAZON · LIMITED PIN"],
    "anime_cute":      ["on amazon · go go go ~", "tap pin ~ amazon"],
}

_BYLINE_POOLS_BY_BOARD: dict[str, list[str]] = {
    "kitchen":   ["By the test kitchen — tested by {rcl} home cooks.",
                  "From the Daily Use desk — read by {rcl} home cooks.",
                  "By the Counter Notes desk — tested by {rcl} home readers.",
                  "By the kitchen-finds desk — tested in {rcl} kitchens."],
    "home_diy":  ["By the Tool Drawer — used by {rcl} home owners.",
                  "From the House Notes desk — vetted by {rcl} home readers.",
                  "By the home-picks desk — tried by {rcl} households."],
    "_default":  ["By the editors — tested by {rcl} home readers."],
}

_MASTHEAD_NAMES_BY_BOARD: dict[str, list[str]] = {
    "kitchen":   ["Kitchen Finds", "Test Kitchen", "Counter Notes", "The Pantry", "Daily Use"],
    "home_diy":  ["Home Picks", "Tool Drawer", "House Notes", "Daily Use", "The Workshop"],
    "_default":  ["Daily Use", "Real Picks", "Honest Finds"],
}

_CATEGORY_LABEL_BY_BOARD: dict[str, str] = {
    "kitchen":  "Kitchen",
    "home_diy": "Home",
}

_SECTION_LABELS_BY_VOICE: dict[str, dict[str, list[str]]] = {
    "editorial_warm":  {"object": ["The Object", "The Pick", "The Item"],
                        "verdict": ["The Verdict", "The Rating"],
                        "price": ["today only", "fresh pick", "fresh today"],
                        "ribbon": ["on amazon", "tap → amazon"],
                        "features_label": ["field notes", "good details", "the spec"],
                        "feature_row_prefix": ["spec", "note", "detail"],
                        "staff_pick": ["★ STAFF PICK", "★ DAILY PICK"]},
    "editorial_cool":  {"object": ["The Object", "The Pick"],
                        "verdict": ["The Verdict", "The Rating"],
                        "price": ["The Price", "Today"],
                        "ribbon": ["on amazon", "tap pin"],
                        "features_label": ["the spec", "good details"],
                        "feature_row_prefix": ["spec", "note"],
                        "staff_pick": ["★ EDITOR PICK"]},
    "glass_dark":      {"object": ["PICK"],
                        "verdict": ["RATING"],
                        "price": ["ON AMAZON", "TODAY"],
                        "ribbon": ["TAP PIN"],
                        "features_label": ["SPEC"],
                        "feature_row_prefix": ["spec"],
                        "staff_pick": ["★ STAFF PICK"]},
    "risograph":       {"object": ["the pick"],
                        "verdict": ["rating"],
                        "price": ["only", "today"],
                        "ribbon": ["amazon"],
                        "features_label": ["the spec"],
                        "feature_row_prefix": ["spec"],
                        "staff_pick": ["★ EDITOR PICK"]},
    "shopee":          {"object": ["TOP PICK"],
                        "verdict": ["RATING"],
                        "price": ["TODAY"],
                        "ribbon": ["ON AMAZON"],
                        "features_label": ["WHY"],
                        "feature_row_prefix": [""],
                        "staff_pick": ["★ TOP PICK"]},
    "anime_cute":      {"object": ["the pick ♥"],
                        "verdict": ["rating ♥"],
                        "price": ["today only ♥"],
                        "ribbon": ["on amazon"],
                        "features_label": ["good stuff"],
                        "feature_row_prefix": ["note"],
                        "staff_pick": ["★ CUTE PICK ♥"]},
}

_MASTHEAD_VOL_FORMATS: dict[str, list[str]] = {
    "editorial_warm":  ["Vol. {month_roman} · {year}", "Issue {month_short} {year}", "{month_long} · {year}"],
    "editorial_cool":  ["Vol. {month_roman} — {month_long} {year}", "{month_long} {year} · Issue"],
    "glass_dark":      ["{month_long} {year}"],
    "risograph":       ["VOL {month_short} {year}"],
    "shopee":          ["{month_long} {year} · TOP"],
    "anime_cute":      ["~ {month_long} {year} ~"],
}

# Right-side metadata column for editorial mastheads — must differ from tagline
# to avoid duplicate text in the same row.
_MASTHEAD_RIGHT_FORMATS: dict[str, list[str]] = {
    "editorial_warm":  ["Online · {month_long} {year}", "Edition {month_short}",
                        "Web · {month_long} {year}"],
    "editorial_cool":  ["Online · {month_long} {year}", "Web Edition {month_short}",
                        "Issue 05 · {month_long} {year}"],
    "glass_dark":      ["ONLINE · {month_long} {year}"],
    "risograph":       ["ONLINE · {month_short} {year}"],
    "shopee":          ["ONLINE · {month_short} {year}"],
    "anime_cute":      ["~ online · {month_short} ~"],
}

# ───────────────────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────────────────

def _stable_rng(asin: str, template_name: str, salt: str = "") -> random.Random:
    """Deterministic RNG seeded by (asin, template_name, salt)."""
    h = hashlib.sha256(f"{asin}|{template_name}|{salt}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


_MONTH_ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI",
                7: "VII", 8: "VIII", 9: "IX", 10: "X", 11: "XI", 12: "XII"}
_MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTH_LONG = ["January", "February", "March", "April", "May", "June",
               "July", "August", "September", "October", "November", "December"]


def _format_month_vars(date_str: str = "") -> dict[str, str]:
    """date_str = 'YYYY-MM' or empty for now."""
    import datetime as _dt
    if date_str:
        y, m = date_str.split("-")[:2]
        year, month = int(y), int(m)
    else:
        now = _dt.datetime.now()
        year, month = now.year, now.month
    return {
        "year": str(year),
        "month_long": _MONTH_LONG[month - 1],
        "month_short": _MONTH_SHORT[month - 1],
        "month_roman": _MONTH_ROMAN[month],
    }


def _format_review_count_short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}m".replace(".0m", "m")
    if n >= 1_000:
        return f"{n // 1_000}k"
    return str(n) if n > 0 else "many"


def _format_review_count_long(n: int) -> str:
    return f"{n:,}" if n > 0 else "many"


def _split_price(price: float | None) -> tuple[str, str]:
    if not price or price <= 0:
        return ("—", "—")
    whole = int(price)
    cents = round((price - whole) * 100)
    return (str(whole), f"{cents:02d}")


def _features_short(features_raw: list[Any]) -> list[str]:
    features = [
        f.strip() for f in features_raw if f and isinstance(f, str)
    ][:4]
    features_short = [
        re.sub(r"\s+", " ", f)[:18].upper().rstrip(".").rstrip()
        for f in features
    ]
    while len(features_short) < 4:
        features_short.append("DAILY USE")
    return features_short


# ───────────────────────────────────────────────────────────────────────────
# Main entry
# ───────────────────────────────────────────────────────────────────────────

@dataclass
class CopyContext:
    """Output bundle — full superset of vars any motion template can need."""
    # Product (existing fields, recomputed)
    title: str
    image_path: str
    price_dollars: str
    price_cents: str
    strike_price: str
    savings_pct: str
    rating: str
    review_count_short: str
    review_count_long: str
    features: list[str]
    size_label: str
    product_short_name: str
    product_subline: str

    # Editorial voice (per-template, per-board, per-asin variant pick)
    masthead_name: str
    masthead_vol: str
    masthead_pre: str
    eyebrow: str
    headline_l1: str
    headline_l2: str
    headline_l3: str
    headline_emphasis_idx: str
    headline_emphasis_word: str
    headline_html: str
    tagline: str
    pull_quote: str
    pull_quote_attr: str
    handwritten_quote: str
    byline_text: str
    cta_primary: str
    cta_secondary: str

    # Section labels (per-template label-mapping)
    section_label_object: str
    section_label_verdict: str
    section_label_price: str
    section_label_features: str
    feature_row_prefix: str
    staff_pick_label: str
    wax_seal_label: str
    wax_seal_ribbon: str

    # Category
    category_label: str

    def to_jinja_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        # Map dataclass field names → Jinja var names the templates use
        d["headline_emphasis"] = d.pop("headline_emphasis_word")
        d["headline_emph_idx"] = int(d.pop("headline_emphasis_idx"))
        return d


def generate_copy(
    product: dict[str, Any],
    template_name: str,
    board: str = "",
) -> dict[str, Any]:
    """
    Top-level entry: produce ALL template vars for a given (product, template, board).

    Deterministic for the same (product.asin, template_name) — re-renders are stable.
    """
    asin = (product.get("asin") or product.get("slug") or "").strip()
    board = (board or product.get("board") or "_default").strip()
    voice = TEMPLATE_VOICES.get(template_name, "editorial_warm")

    title = (product.get("title") or "").strip()
    brand_hint = (product.get("brand") or "").strip()
    brand, product_short_name = parse_product_name(title, brand_hint)
    if not product_short_name and brand:
        product_short_name = brand
    elif brand and product_short_name and brand.lower() not in product_short_name.lower():
        product_short_name = f"{brand} {product_short_name}".strip()

    product_subline = _compose_subline(product, product_short_name)
    size_label = _extract_size_label(title)

    rating_raw = product.get("rating")
    try:
        rating = float(rating_raw) if rating_raw is not None else 4.5
    except (TypeError, ValueError):
        rating = 4.5
    review_raw = product.get("review_count")
    try:
        review_count = int(review_raw) if review_raw is not None else 0
    except (TypeError, ValueError):
        review_count = 0
    price_raw = product.get("price")
    try:
        price_f = float(price_raw) if price_raw is not None else 0.0
    except (TypeError, ValueError):
        price_f = 0.0

    pd, pc = _split_price(price_f)
    rev_short = _format_review_count_short(review_count)
    rev_long = _format_review_count_long(review_count)
    features = _features_short(product.get("features") or [])

    # Variant picks — deterministic per (asin, template)
    rng = _stable_rng(asin, template_name)
    months = _format_month_vars()

    masthead_names = _MASTHEAD_NAMES_BY_BOARD.get(board) or _MASTHEAD_NAMES_BY_BOARD["_default"]
    masthead_name = rng.choice(masthead_names)
    masthead_vol_template = rng.choice(_MASTHEAD_VOL_FORMATS[voice])
    masthead_vol = masthead_vol_template.format(**months)

    headline_pool = _HEADLINE_POOLS.get(voice) or _HEADLINE_POOLS["editorial_warm"]
    h = rng.choice(headline_pool)
    h_idx = int(h.get("emph", "2"))
    h_words = [h["l1"], h.get("l2", ""), h.get("l3", "")]
    h_emphasis_word = h_words[h_idx] if 0 <= h_idx < len(h_words) and h_words[h_idx] else h_words[-1]
    # Pre-render headline HTML with emphasis class wrapping. Templates style .emph
    # per voice (italic-orange for editorial, gold-gradient for glass-dark, etc.).
    headline_parts = []
    for i, line in enumerate(h_words):
        if not line:
            continue
        if i == h_idx:
            headline_parts.append(f'<em class="emph">{line}</em>')
        else:
            headline_parts.append(line)
    headline_html = "<br>".join(headline_parts)

    pq_pool = _PULL_QUOTE_POOLS.get(voice) or _PULL_QUOTE_POOLS["editorial_warm"]
    pq, pq_attr = rng.choice(pq_pool)

    tagline_pool = _TAGLINE_POOLS.get(voice) or _TAGLINE_POOLS["editorial_warm"]
    tagline = rng.choice(tagline_pool)

    hw_pool = _PULL_QUOTE_LIVES_AS_HANDWRITTEN_POOLS.get(voice) or _PULL_QUOTE_LIVES_AS_HANDWRITTEN_POOLS["editorial_warm"]
    handwritten_quote = rng.choice(hw_pool)

    cta_primary = rng.choice(_CTA_PRIMARY_POOLS.get(voice) or _CTA_PRIMARY_POOLS["editorial_warm"])
    cta_secondary = rng.choice(_CTA_SECONDARY_POOLS.get(voice) or _CTA_SECONDARY_POOLS["editorial_warm"])

    byline_pool = _BYLINE_POOLS_BY_BOARD.get(board) or _BYLINE_POOLS_BY_BOARD["_default"]
    byline_text = rng.choice(byline_pool).format(rcl=rev_long)

    sl = _SECTION_LABELS_BY_VOICE.get(voice) or _SECTION_LABELS_BY_VOICE["editorial_warm"]
    section_label_object = rng.choice(sl["object"])
    section_label_verdict = rng.choice(sl["verdict"])
    section_label_price = rng.choice(sl["price"])
    section_label_features = rng.choice(sl["features_label"])
    feature_row_prefix = rng.choice(sl["feature_row_prefix"])
    staff_pick_label = rng.choice(sl["staff_pick"])
    wax_seal_label = rng.choice(sl["price"])
    wax_seal_ribbon = rng.choice(sl["ribbon"])

    eyebrow = f"{tagline} · {months['month_short']} {months['year']}"
    # masthead_pre: distinct right-side editorial metadata (avoids duplicating tagline)
    masthead_pre_template = rng.choice(
        _MASTHEAD_RIGHT_FORMATS.get(voice) or _MASTHEAD_RIGHT_FORMATS["editorial_warm"]
    )
    masthead_pre = masthead_pre_template.format(**months)

    category_label = _CATEGORY_LABEL_BY_BOARD.get(board, "Pick")

    ctx = CopyContext(
        title=title,
        image_path="assets/product.jpg",
        price_dollars=pd, price_cents=pc,
        strike_price="", savings_pct="",
        rating=f"{rating:.1f}",
        review_count_short=rev_short,
        review_count_long=rev_long,
        features=features,
        size_label=size_label,
        product_short_name=product_short_name or brand or "the pick",
        product_subline=product_subline,
        masthead_name=masthead_name,
        masthead_vol=masthead_vol,
        masthead_pre=masthead_pre,
        eyebrow=eyebrow,
        headline_l1=h_words[0],
        headline_l2=h_words[1],
        headline_l3=h_words[2],
        headline_emphasis_idx=str(h_idx),
        headline_emphasis_word=h_emphasis_word,
        headline_html=headline_html,
        tagline=tagline,
        pull_quote=pq,
        pull_quote_attr=pq_attr,
        handwritten_quote=handwritten_quote,
        byline_text=byline_text,
        cta_primary=cta_primary,
        cta_secondary=cta_secondary,
        section_label_object=section_label_object,
        section_label_verdict=section_label_verdict,
        section_label_price=section_label_price,
        section_label_features=section_label_features,
        feature_row_prefix=feature_row_prefix,
        staff_pick_label=staff_pick_label,
        wax_seal_label=wax_seal_label,
        wax_seal_ribbon=wax_seal_ribbon,
        category_label=category_label,
    )

    return ctx.to_jinja_dict()


# Future extension point (Phase 2): LLM-based copy gen.
# If GEMINI_API_KEY is set in environment, swap to LLM path for fresher per-pin copy.
def _llm_copy_available() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
