"""
pinterest_video_poster.py — Post video (MP4) pins via Playwright using real Chrome.

Subclasses PinterestBrowserPoster to inherit the battle-tested create_pin() flow
(2026-05-11 React-controlled title/role=combobox description handling).

Difference: uses real Chrome (channel="chrome") instead of bundled Chromium —
H.264 codec required for Pinterest video upload preview. Pinterest's pin builder
accepts video and image through the same upload input.

Usage:
    with PinterestVideoPoster(state_path=..., headless=True, debug_dir=...) as p:
        url = p.create_pin(
            image_path="/path/to/motion.mp4",  # parameter accepts mp4 too
            title=..., description=..., destination_url=..., board_name=...,
        )
"""
from __future__ import annotations

import logging
from playwright.sync_api import sync_playwright

from lib.pinterest_browser_poster import (
    PinterestBrowserPoster,
    STEALTH_INIT_SCRIPT,
    USER_AGENT,
)

logger = logging.getLogger(__name__)


class PinterestVideoPoster(PinterestBrowserPoster):
    """Same flow as PinterestBrowserPoster, but launches real Chrome for H.264."""

    def start(self) -> None:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            channel="chrome",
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
