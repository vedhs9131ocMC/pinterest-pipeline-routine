"""
test_post_single.py — Post the PoC pin to Pinterest as the first end-to-end test.

Uses storage_state from data/pinterest_session.json + PoC pin image.
Posts to "Kitchen Finds" board on vedhs9131.

Usage:
    python scripts/test_post_single.py [--headed]

Set HEADED=1 env var to run with a visible browser (debugging).
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.pinterest_browser_poster import (  # noqa: E402
    PinterestBrowserPoster,
    PinterestPosterError,
)
from lib.config import amazon_url, BOARDS  # noqa: E402
from lib.affiliate_url_validator import validate_pin, log_dead_pin  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("test_post_single")

# --- Pin metadata (Dash Mini Rice Cooker PoC) ---
IMAGE_PATH = ROOT / "assets" / "poc_pin_dash_mini.png"
TITLE = "Dash Mini Rice Cooker — Perfect Rice in 20 Minutes"
DESCRIPTION = (
    "Compact 2-cup rice cooker that fits any kitchen. One-touch cook, keep-warm mode, "
    "and a nonstick pot — perfect rice every time in 20 minutes. Ideal for small "
    "kitchens, dorm rooms, RVs, and busy weeknights. 4.4 stars, 46,919 reviews. "
    "#DashMini #KitchenFinds #RiceCooker #SmallKitchen #DormRoom #KitchenEssentials"
)
ASIN = "B07CHZP91L"  # DASH Mini Rice Cooker DRCM200BK Black, verified live 2026-04-26
DESTINATION_URL = amazon_url(ASIN)
BOARD_NAME = BOARDS["kitchen"]

SESSION_PATH = ROOT / "data" / "pinterest_session.json"


def main() -> int:
    headed = "--headed" in sys.argv or os.environ.get("HEADED") == "1"

    if not SESSION_PATH.exists():
        log.error(f"Session file missing: {SESSION_PATH}")
        log.error("Run scripts/export_session.py first to generate it.")
        return 1
    if not IMAGE_PATH.exists():
        log.error(f"Pin image missing: {IMAGE_PATH}")
        return 1

    log.info("=" * 60)
    log.info(f"Title:       {TITLE}")
    log.info(f"Image:       {IMAGE_PATH.name}")
    log.info(f"Board:       {BOARD_NAME}")
    log.info(f"ASIN:        {ASIN}")
    log.info(f"Destination: {DESTINATION_URL}")
    log.info(f"Headless:    {not headed}")
    log.info("=" * 60)

    log.info("Pre-flight: validating affiliate URL + ASIN live status")
    ok, reasons = validate_pin(ASIN, DESTINATION_URL)
    if not ok:
        log_dead_pin(ASIN, DESTINATION_URL, reasons, log_path=str(ROOT / "data" / "dead-asins.log"))
        log.error("VALIDATION FAILED — aborting publish to avoid wasted pin")
        for r in reasons:
            log.error(f"  - {r}")
        return 2
    log.info("Pre-flight PASSED")

    try:
        with PinterestBrowserPoster(
            state_path=SESSION_PATH,
            headless=not headed,
            slow_mo_ms=200 if headed else 0,
        ) as poster:
            pin_url = poster.create_pin(
                image_path=IMAGE_PATH,
                title=TITLE,
                description=DESCRIPTION,
                destination_url=DESTINATION_URL,
                board_name=BOARD_NAME,
            )
            log.info("=" * 60)
            log.info(f"SUCCESS — pin URL: {pin_url}")
            log.info("=" * 60)
            return 0
    except PinterestPosterError as e:
        log.error(f"FAILED: {e}")
        return 1
    except Exception as e:
        log.exception(f"UNEXPECTED ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
