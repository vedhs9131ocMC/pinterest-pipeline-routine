"""
keyword_rotation.py — Daily keyword cycling across categories.

Keywords alternate daily between categories (kitchen / home_diy).
Each category has a pool; pool cycles by day-of-year to avoid repetition.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

Category = Literal["kitchen", "home_diy"]

KEYWORD_POOLS: dict[Category, list[str]] = {
    "kitchen": [
        "rice cooker",
        "air fryer",
        "blender",
        "stand mixer",
        "pressure cooker",
        "coffee maker",
        "food processor",
        "toaster oven",
        "electric kettle",
        "slow cooker",
        "immersion blender",
        "waffle maker",
        "espresso machine",
        "knife set",
        "cookware set",
    ],
    "home_diy": [
        "cordless drill",
        "tool organizer",
        "storage bins",
        "shelving unit",
        "ladder",
        "tool set",
        "measuring tape",
        "power saw",
        "stud finder",
        "drill bit set",
        "workbench",
        "tool bag",
        "label maker",
        "caulk gun",
        "laser level",
    ],
}


def todays_category(today: date | None = None) -> Category:
    """Monday/Wednesday/Friday/Sunday = kitchen. Tue/Thu/Sat = home_diy."""
    today = today or date.today()
    # isoweekday: Mon=1, Tue=2, ..., Sun=7
    return "home_diy" if today.isoweekday() in {2, 4, 6} else "kitchen"


def todays_keyword(today: date | None = None) -> tuple[Category, str]:
    """Pick today's category + keyword, cycling through category pool by day-of-year."""
    today = today or date.today()
    category = todays_category(today)
    pool = KEYWORD_POOLS[category]
    # day-of-year modulo pool size → stable rotation across the year
    idx = today.timetuple().tm_yday % len(pool)
    return category, pool[idx]


def board_for_category(category: Category) -> str:
    """Maps category → Pinterest board name."""
    return {
        "kitchen": "Kitchen Finds",
        "home_diy": "Home DIY Essentials",
    }[category]
