"""
LIVE PoC: publish Etekcity video pin to vedhs9131 Kitchen Finds board.

Uses real Chrome (channel="chrome") for H.264 codec support.
Subclasses PinterestBrowserPoster to inherit battle-tested create_pin() flow
(which handles UI changes from 2026-05-08 React-controlled title/description).

After publish:
- Captures published pin URL
- Caller should verify destination URL preserves affiliate tag
- Caller should delete test pin from board
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

# repo root
sys.path.insert(0, "/root/repos/pinterest-pipeline-routine")

from lib.pinterest_browser_poster import PinterestBrowserPoster, USER_AGENT, STEALTH_INIT_SCRIPT

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


class PinterestVideoPoster(PinterestBrowserPoster):
    """Same as PinterestBrowserPoster but uses real Chrome (with H.264 codec)."""

    def start(self) -> None:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            channel="chrome",  # KEY: real Chrome, not bundled Chromium
            headless=self.headless,
            slow_mo=self.slow_mo_ms,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ],
        )
        self._context = self._browser.new_context(
            storage_state=str(self.state_path),
            viewport={"width": self.viewport[0], "height": self.viewport[1]},
            user_agent=USER_AGENT,
            locale="en-US",
        )
        self._context.add_init_script(STEALTH_INIT_SCRIPT)
        self._page = self._context.new_page()


def main():
    repo_root = Path("/root/repos/pinterest-pipeline-routine")
    mp4_path = repo_root / "test_motion" / "renders" / "m1-v2-kraft-vps.mp4"
    session_path = repo_root / "data" / "pinterest_session.json"

    debug_dir = repo_root / "data" / "debug" / f"video_live_{int(time.time())}"
    debug_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"MP4: {mp4_path} ({mp4_path.stat().st_size} bytes)")
    logger.info(f"Debug: {debug_dir}")

    # Pin metadata
    pin_data = {
        "image_path": str(mp4_path),  # parameter is named "image_path" but accepts MP4
        "title": "Etekcity 5 KG Digital Kitchen Scale - Editor's Pick",
        "description": "The little stainless scale 173,000 home cooks quietly agree on. 5 kg capacity, 5 units (oz, lb, g, mL), backlit LCD, 304 stainless steel. Tested in real kitchens — quietly perfect.",
        "destination_url": "https://amazon.com/dp/B0113UZJE2?tag=homediy086-20&utm_source=Pinterest&utm_medium=organic",
        "board_name": "Kitchen Finds",
    }
    logger.info(f"Posting to board '{pin_data['board_name']}'")
    logger.info(f"Destination: {pin_data['destination_url']}")

    with PinterestVideoPoster(
        state_path=session_path,
        headless=True,
        debug_dir=debug_dir,
    ) as poster:
        # Existing create_pin handles upload + form fill + publish + URL capture
        # (battle-tested 2026-05-11 for image pins; should work for video too since
        # Pinterest's pin builder is unified UI)
        try:
            published_url = poster.create_pin(**pin_data)
            logger.info(f"✅ PUBLISHED: {published_url}")
            print(f"\nPIN_URL={published_url}\n")
        except Exception as e:
            logger.error(f"❌ FAILED: {e}")
            raise


if __name__ == "__main__":
    main()
