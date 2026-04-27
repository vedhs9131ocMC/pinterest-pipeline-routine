"""
export_session.py — Save Pinterest browser session for headless reuse.

Run locally on your dev machine (Windows). Opens a real Chrome window,
waits for you to log in to Pinterest manually, then saves the session
state to a JSON file. Transfer that file to the VPS for the poster to use.

Usage:
    python scripts/export_session.py

Output:
    data/pinterest_session.json
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "pinterest_session.json"
LOGIN_URL = "https://www.pinterest.com/login/"
HOME_URL = "https://www.pinterest.com/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def main() -> int:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=USER_AGENT,
            locale="en-US",
        )
        page = context.new_page()
        page.goto(LOGIN_URL)

        print("=" * 60)
        print("Browser opened. Please log in to Pinterest manually.")
        print("After login, navigate to your profile or feed.")
        print("Then come back here and press ENTER to save session.")
        print("=" * 60)
        input("Press ENTER when logged in: ")

        # Sanity check — log current URL so Harto can verify login worked
        print(f"Current page URL: {page.url}")
        page.wait_for_timeout(1000)

        context.storage_state(path=str(OUTPUT_PATH))
        print(f"\nSession saved to: {OUTPUT_PATH}")
        print(f"File size: {OUTPUT_PATH.stat().st_size:,} bytes")

        browser.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
