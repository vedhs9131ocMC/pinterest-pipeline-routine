"""
DRY-RUN PoC: upload MP4 to Pinterest pin builder, observe Pinterest's response.

Goal: answer questions before extending pinterest_browser_poster.py for video:
- Does Pinterest pin builder accept MP4 via the same input[type=file]?
- Does it show a video preview after upload?
- Does it add a cover-image selection step?
- Does the upload take significantly longer than image upload?
- Are the title/description/link/board fields present and same selectors?

Does NOT publish. Stops after form upload + 15s observation window.
Outputs: timestamped debug screenshots in data/debug/.
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

# repo root
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.pinterest_browser_poster import PinterestBrowserPoster, PIN_BUILDER_URL

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def main():
    repo_root = Path(__file__).resolve().parents[1]
    mp4_path = repo_root / "test_motion" / "renders" / "m1-v2-kraft-vps-baseline.mp4"
    if not mp4_path.exists():
        raise FileNotFoundError(f"MP4 not found: {mp4_path}")

    session_path = repo_root / "data" / "pinterest_session.json"
    if not session_path.exists():
        raise FileNotFoundError(f"Session not found: {session_path}")

    logger.info(f"MP4: {mp4_path} ({mp4_path.stat().st_size} bytes)")
    logger.info(f"Session: {session_path}")

    debug_dir = repo_root / "data" / "debug" / f"video_dry_{int(time.time())}"
    debug_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Debug artifacts: {debug_dir}")

    with PinterestBrowserPoster(
        state_path=session_path,
        headless=True,
        debug_dir=debug_dir,
    ) as poster:
        page = poster.page

        if not poster.verify_logged_in():
            raise RuntimeError("Not logged in — session expired?")
        logger.info("Logged in OK")

        # Navigate to pin builder
        logger.info(f"Navigating to {PIN_BUILDER_URL}")
        page.goto(PIN_BUILDER_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        page.screenshot(path=str(debug_dir / "01_pin_builder_landed.png"))

        # Find file input
        file_inputs = page.locator('input[type="file"]')
        n_inputs = file_inputs.count()
        logger.info(f"Found {n_inputs} file input(s)")

        if n_inputs == 0:
            raise RuntimeError("No file input on pin builder")

        # Probe file input accept attribute
        for i in range(n_inputs):
            inp = file_inputs.nth(i)
            accept = inp.get_attribute("accept") or "(no accept attr)"
            multiple = inp.get_attribute("multiple") or "no"
            logger.info(f"  File input #{i}: accept='{accept}', multiple={multiple}")

        # Upload MP4 via first file input
        logger.info(f"Uploading {mp4_path.name} ({mp4_path.stat().st_size / 1024:.1f} KB)")
        try:
            file_inputs.first.set_input_files(str(mp4_path))
        except Exception as e:
            logger.error(f"Upload failed: {e}")
            page.screenshot(path=str(debug_dir / "02_upload_error.png"))
            raise

        logger.info("File set on input. Waiting 5s for Pinterest to process.")
        page.wait_for_timeout(5000)
        page.screenshot(path=str(debug_dir / "02_after_5s.png"))

        # Detect what UI elements are now present
        logger.info("Probing page state after upload:")

        observations = {
            "video element": page.locator("video").count(),
            "img preview (canvas-based)": page.locator('[data-test-id*="upload"] img, [class*="preview" i] img').count(),
            "title input visible": page.locator('input[id*="title" i], textarea[placeholder*="title" i], [aria-label*="title" i][role="textbox"]').count(),
            "description editor visible": page.locator('div[contenteditable="true"][aria-label*="describe" i]').count(),
            "link input visible": page.locator('input[placeholder*="link" i], input[type="url"]').count(),
            "board selector visible": page.locator('[data-test-id="board-dropdown-select-button"], button:has-text("Choose a board")').count(),
            "publish button visible": page.locator('button:has-text("Publish")').count(),
            "error messages": page.locator('[role="alert"], [class*="error" i]').count(),
            "loading indicator": page.locator('[class*="loading" i], [class*="spinner" i]').count(),
            "cover image step": page.locator('text=/cover/i, text=/thumbnail/i').count(),
        }
        for k, v in observations.items():
            logger.info(f"  {k}: {v}")

        # Look for error text
        body_text = page.evaluate("() => document.body.innerText").lower()
        suspicious_words = ["error", "unsupported", "invalid", "failed", "try again"]
        for word in suspicious_words:
            if word in body_text:
                idx = body_text.find(word)
                ctx = body_text[max(0, idx - 60) : idx + 120]
                logger.warning(f"  Found '{word}' near: ...{ctx}...")

        # Wait another 10s for slow processing
        logger.info("Waiting another 10s in case of slow video processing")
        page.wait_for_timeout(10000)
        page.screenshot(path=str(debug_dir / "03_after_15s.png"))

        # Re-probe
        logger.info("Re-probe after 15s total:")
        for k, sel in {
            "video element": "video",
            "title field": 'input[id*="title" i], textarea[placeholder*="title" i]',
            "publish button": 'button:has-text("Publish")',
        }.items():
            logger.info(f"  {k}: {page.locator(sel).count()}")

        # Final state
        page.screenshot(path=str(debug_dir / "04_final.png"))
        logger.info(f"Screenshots saved to {debug_dir}")
        logger.info("DRY RUN complete. Pin NOT published.")


if __name__ == "__main__":
    main()
