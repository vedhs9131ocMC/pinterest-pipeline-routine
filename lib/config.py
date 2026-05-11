"""
config.py — shared constants for the Pinterest pipeline.

Single source of truth for affiliate tag, board names, schedule slots,
and validation gates. Imported by all pipeline modules.
"""
from __future__ import annotations

AFFILIATE_TAG = "homediy086-20"

BOARDS = {
    "kitchen": "Kitchen Finds",
    "home_diy": "Home DIY Essentials",
}

BOARD_IDS = {
    "kitchen": "1123226032004994427",
    "home_diy": "1123226032004999675",
}

SCHEDULE_SLOTS_WIB = [
    ("morning", "09:00", "10:30"),
    ("noon", "12:30", "14:00"),
    ("evening", "20:00", "22:00"),
]

DAILY_PIN_RAMP = {
    1: 2, 2: 2, 3: 2,
    4: 3, 5: 3, 6: 3, 7: 3,
    8: 5,
}

VALIDATION = {
    "max_dead_pin_ratio": 0.20,
    "asin_check_timeout_sec": 15,
    "pre_publish_recheck_sec": 60,
    "post_publish_click_verify": True,
}

DEAD_ASIN_LOG = "data/dead-asins.log"


def amazon_url(asin: str, with_tag: bool = True) -> str:
    base = f"https://www.amazon.com/dp/{asin}"
    return f"{base}?tag={AFFILIATE_TAG}" if with_tag else base
