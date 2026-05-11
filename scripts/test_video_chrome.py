"""
PoC: upload MP4 to Pinterest using real Chrome (with H.264 codec) instead of bundled Chromium.

Theory: Pinterest's pre-flight check probes the video via <video> element. Chromium
without proprietary codecs returns "can't play H.264" → Pinterest assumes file not H.264.
Chrome (Google branded) includes H.264 codec → probe succeeds.

Dry run only. No publish. Outputs debug screenshots.
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

PIN_BUILDER_URL = "https://www.pinterest.com/pin-creation-tool/"


def main():
    repo_root = Path("/root/repos/pinterest-pipeline-routine")
    mp4_path = repo_root / "test_motion" / "renders" / "m1-v2-kraft-vps.mp4"
    session_path = repo_root / "data" / "pinterest_session.json"

    debug_dir = repo_root / "data" / "debug" / f"video_chrome_{int(time.time())}"
    debug_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"MP4: {mp4_path} ({mp4_path.stat().st_size} bytes)")
    logger.info(f"Debug: {debug_dir}")

    with sync_playwright() as p:
        # Use real Chrome with H.264 codec
        browser = p.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox"],
        )
        context = browser.new_context(
            storage_state=str(session_path),
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        logger.info(f"Navigating to {PIN_BUILDER_URL}")
        page.goto(PIN_BUILDER_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        page.screenshot(path=str(debug_dir / "01_pin_builder.png"))

        file_input = page.locator('input[type="file"]').first
        if file_input.count() == 0:
            raise RuntimeError("No file input found")

        accept = file_input.get_attribute("accept")
        logger.info(f"File input accept: {accept}")

        logger.info(f"Uploading {mp4_path.name}")
        file_input.set_input_files(str(mp4_path))

        logger.info("Waiting 8s for Pinterest to process video")
        page.wait_for_timeout(8000)
        page.screenshot(path=str(debug_dir / "02_after_8s.png"))

        # Probe state
        observations = {
            "video element": page.locator("video").count(),
            "title field visible": page.locator('input[id*="title" i], textarea[placeholder*="title" i]').count(),
            "description editor": page.locator('div[contenteditable="true"][aria-label*="describe" i]').count(),
            "link input": page.locator('input[placeholder*="link" i], input[type="url"]').count(),
            "board selector": page.locator('[data-test-id="board-dropdown-select-button"], button:has-text("Choose a board")').count(),
            "publish button": page.locator('button:has-text("Publish")').count(),
            "error alerts": page.locator('[role="alert"]').count(),
        }
        logger.info("State after upload:")
        for k, v in observations.items():
            logger.info(f"  {k}: {v}")

        # Check for any error text
        body_text = page.evaluate("() => document.body.innerText").lower()
        for word in ["error", "unsupported", "invalid", "not encoded", "ProRes".lower()]:
            if word in body_text:
                idx = body_text.find(word)
                ctx = body_text[max(0, idx - 80) : idx + 150]
                logger.warning(f"  Found '{word}' near: ...{ctx}...")

        # Wait longer for video processing
        logger.info("Waiting 15s more for video processing to complete")
        page.wait_for_timeout(15000)
        page.screenshot(path=str(debug_dir / "03_after_23s.png"))

        # Re-probe
        observations_2 = {
            "video element": page.locator("video").count(),
            "publish button": page.locator('button:has-text("Publish")').count(),
            "errors": page.locator('[role="alert"]').count(),
        }
        logger.info("State after 23s total:")
        for k, v in observations_2.items():
            logger.info(f"  {k}: {v}")

        page.screenshot(path=str(debug_dir / "04_final.png"))
        logger.info("DRY RUN complete")

        browser.close()


if __name__ == "__main__":
    main()
