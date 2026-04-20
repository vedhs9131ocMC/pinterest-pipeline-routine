"""Smoke test: keyword rotation, scheduler, manifest — no network deps."""
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from lib.keyword_rotation import todays_keyword, board_for_category, KEYWORD_POOLS
from lib.scheduler import build_schedule
from lib.manifest import build_manifest, make_pin_id, write_manifest


def test_keyword_rotation():
    # Monday 2026-04-20 → kitchen
    category, kw = todays_keyword(date(2026, 4, 20))
    assert category == "kitchen", f"expected kitchen, got {category}"
    assert kw in KEYWORD_POOLS["kitchen"]
    # Tuesday → home_diy
    category, kw = todays_keyword(date(2026, 4, 21))
    assert category == "home_diy"
    print(f"keyword rotation OK — Mon: kitchen, Tue: home_diy")


def test_scheduler():
    slots = build_schedule(date(2026, 4, 21), num_pins=5)
    assert len(slots) == 5
    # Check slots distribute across 3 windows
    slot_indices = [s.slot_index for s in slots]
    assert set(slot_indices[:3]) == {0, 1, 2}, f"first 3 pins not in unique slots: {slot_indices}"
    print(f"scheduler OK — 5 pins scheduled:")
    for s in slots:
        print(f"  slot {s.slot_index}: {s.scheduled_at.isoformat()}")


def test_manifest():
    pin_id = make_pin_id("kitchen", "2026-04-21", "rice cooker", "Dash", variant=1)
    assert pin_id == "kitchen_2026-04-21_rice-cooker_dash_v1", pin_id
    m = build_manifest(
        pin_id=pin_id,
        product={"asin": "B0FT46M9XR", "brand": "Dash", "price": 26.70, "price_tier": "budget"},
        pin_attributes={"template_variant": "style_1_budget", "hook_angle": "price"},
        posting={"board": "Kitchen Finds", "slot": 1},
    )
    assert m["schema_version"] == 1
    assert m["pin_id"] == pin_id
    assert m["performance"]["score"] is None
    out = Path(REPO) / "tests" / "output_manifest.json"
    write_manifest(m, out)
    print(f"manifest OK — {out}")


if __name__ == "__main__":
    test_keyword_rotation()
    test_scheduler()
    test_manifest()
    print("\nall utils tests PASS")
