"""
pinterest_browser_poster.py — Post Pinterest pins via Playwright browser automation.

Uses an exported storage_state.json to bypass login (no credentials at runtime).
Designed for headless+stealth operation on a VPS, with headed mode for debugging.

Selectors are deliberately multi-fallback because Pinterest's DOM changes often.
On failure the page screenshot is saved to data/debug/ for inspection.

Usage:
    with PinterestBrowserPoster(state_path="data/pinterest_session.json") as poster:
        url = poster.create_pin(
            image_path="assets/poc_pin_dash_mini.png",
            title="Dash Mini Waffle Maker",
            description="...",
            destination_url="https://www.amazon.com/dp/...",
            board_name="Kitchen Finds",
        )
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

PINTEREST_HOME = "https://www.pinterest.com/"
PIN_BUILDER_URL = "https://www.pinterest.com/pin-creation-tool/"

STEALTH_INIT_SCRIPT = """
// Hide webdriver flag
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// Add chrome runtime
window.chrome = window.chrome || { runtime: {} };

// Plugins length > 0
Object.defineProperty(navigator, 'plugins', {
  get: () => [1, 2, 3, 4, 5],
});

// Languages
Object.defineProperty(navigator, 'languages', {
  get: () => ['en-US', 'en'],
});
"""


class PinterestPosterError(Exception):
    pass


class PinterestBrowserPoster:
    def __init__(
        self,
        state_path: str | Path,
        headless: bool = True,
        viewport: tuple[int, int] = (1280, 800),
        slow_mo_ms: int = 0,
        debug_dir: str | Path | None = None,
    ) -> None:
        self.state_path = Path(state_path)
        if not self.state_path.exists():
            raise PinterestPosterError(f"storage_state not found: {state_path}")
        self.headless = headless
        self.viewport = viewport
        self.slow_mo_ms = slow_mo_ms
        self.debug_dir = Path(debug_dir) if debug_dir else self.state_path.parent / "debug"
        self.debug_dir.mkdir(parents=True, exist_ok=True)

        self._pw: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self) -> None:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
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

    def stop(self) -> None:
        try:
            if self._context:
                self._context.close()
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        finally:
            self._page = self._browser = self._context = self._pw = None

    @property
    def page(self) -> Page:
        if not self._page:
            raise PinterestPosterError("Call start() before using page")
        return self._page

    def _save_debug_artifact(self, label: str) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.debug_dir / f"{ts}_{label}.png"
        try:
            self.page.screenshot(path=str(path), full_page=True)
            logger.warning(f"Saved debug screenshot: {path}")
        except Exception as e:
            logger.error(f"Could not save debug screenshot: {e}")
        return path

    def verify_logged_in(self, timeout_ms: int = 15000) -> bool:
        page = self.page
        page.goto(PINTEREST_HOME, wait_until="domcontentloaded")
        try:
            page.wait_for_selector(
                '[data-test-id="header-profile"], '
                '[data-test-id="header-profile-button"], '
                'div[aria-label*="profile" i][role="button"]',
                timeout=timeout_ms,
            )
            return True
        except PlaywrightTimeoutError:
            self._save_debug_artifact("login_check_failed")
            return False

    def create_pin(
        self,
        image_path: str | Path,
        title: str,
        description: str,
        destination_url: str,
        board_name: str,
    ) -> str:
        page = self.page
        image_path = Path(image_path)
        if not image_path.exists():
            raise PinterestPosterError(f"image not found: {image_path}")

        if not self.verify_logged_in():
            raise PinterestPosterError("Not logged in — session may have expired")

        # Navigate to pin builder
        logger.info("Navigating to pin builder")
        page.goto(PIN_BUILDER_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)

        # Pinterest 2026-05-12: with accumulated pin drafts, builder opens with
        # "Pin drafts (N)" sidebar pinned open, shifting layout. Dismiss it.
        self._dismiss_drafts_panel()

        # Upload image — file input is hidden but exists in DOM
        logger.info(f"Uploading image: {image_path}")
        try:
            file_input = page.locator('input[type="file"]').first
            file_input.set_input_files(str(image_path))
        except Exception as e:
            self._save_debug_artifact("upload_failed")
            raise PinterestPosterError(f"image upload failed: {e}") from e

        # Wait longer for video uploads (MP4) — Pinterest needs more time to
        # process + preview-generate. 10s covers both image and video.
        page.wait_for_timeout(10000)

        # --- Title ---
        # Pinterest 2026-05 storyboard pin builder. Anchor: #storyboard-selector-title.
        # Use keystroke-based fill (.type) NOT .fill() — title is a React-controlled
        # input and .fill() silently fails to trigger onChange, leaving the field empty
        # while Playwright reports success. (Verified 2026-05-11 smoke test failure.)
        # 2026-05-12: 3 retry attempts (Pinterest occasionally takes longer to mount
        # title control after MP4 upload — first fill lands on empty/detached node).
        logger.info("Filling title")
        title_filled = False
        for attempt in range(3):
            if attempt > 0:
                logger.info(f"Title: retry attempt {attempt+1}/3 after 4s wait")
                page.wait_for_timeout(4000)
            if self._fill_title_robust(title):
                title_filled = True
                break
        if not title_filled:
            self._save_debug_artifact("title_not_found")
            raise PinterestPosterError("Could not find title field")

        # Settle: let Pinterest's auto-save + re-render complete before touching
        # description. Without this gap the description editor may be unmounted.
        page.wait_for_timeout(2500)

        # --- Description ---
        # Pinterest 2026-05 storyboard pin builder. DOM probe v3 (2026-05-11):
        #   - DIV[aria-label="Describe your Pin"][contenteditable="true"][role="combobox"]
        #   - Class includes "public-DraftEditor-content"
        #   - Position y=863, height=19px (thin — Playwright state="visible" can be flaky)
        # role="combobox" causes Pinterest to redirect focus on .focus() calls.
        # Robust path: wait_for_selector(state="attached") + Locator.click(force=True)
        # + keyboard.type + read-back verify. JS focus + legacy fallbacks retained.
        logger.info("Filling description (robust primary)")
        desc_filled = self._fill_description_robust(description)
        if not desc_filled:
            logger.info("Robust path failed; trying JS focus + keyboard.type")
            desc_filled = self._fill_description_via_js(description)
        if not desc_filled:
            logger.info("JS path failed; trying contenteditable fallback")
            desc_filled = self._fill_contenteditable(
                [
                    '[data-test-id="comment-editor-container"] [contenteditable="true"]',
                    'div[contenteditable="true"][aria-label="Describe your Pin"]',
                    'div[contenteditable="true"][aria-label*="describe" i]',
                    'div[contenteditable="true"][aria-label*="description" i]',
                    '.public-DraftEditor-content',
                ],
                description,
            )
        if not desc_filled:
            # legacy textarea-based selectors as last resort
            desc_filled = self._fill_first_visible(
                [
                    'textarea[placeholder*="detailed description" i]',
                    'textarea[placeholder*="description" i]',
                    'textarea[placeholder*="detailed" i]',
                    '[data-test-id="pin-draft-description"] textarea',
                ],
                description,
            )
        if not desc_filled:
            self._save_debug_artifact("desc_not_found")
            raise PinterestPosterError("Could not find description field")

        # --- Destination link ---
        logger.info("Filling destination URL")
        link_filled = self._fill_first_visible(
            [
                'input[placeholder*="link" i]',
                'input[placeholder*="add a link" i]',
                '[data-test-id="pin-draft-link"] input',
                'input[type="url"]',
            ],
            destination_url,
        )
        if not link_filled:
            self._save_debug_artifact("link_not_found")
            raise PinterestPosterError("Could not find destination link field")

        page.wait_for_timeout(800)

        # --- Board selector ---
        logger.info(f"Selecting board: {board_name}")
        board_btn_selectors = [
            '[data-test-id="board-dropdown-select-button"]',
            'button:has-text("Choose a board")',
            'button:has-text("Select")',
            '[aria-label*="board" i][role="button"]',
        ]
        board_btn = self._first_visible(board_btn_selectors)
        if not board_btn:
            self._save_debug_artifact("board_button_not_found")
            raise PinterestPosterError("Could not find board selector button")
        board_btn.click()
        page.wait_for_timeout(1500)

        # Search for the board if a search input appears
        search_input = self._first_visible(
            [
                'input[placeholder*="Search" i]',
                'input[type="search"]',
                'input[aria-label*="search" i]',
            ],
            timeout_ms=2000,
        )
        if search_input:
            search_input.fill(board_name)
            page.wait_for_timeout(1000)

        # Click the matching board option
        board_option = None
        # Strategy 1: role=button with exact name
        try:
            cand = page.get_by_role("button", name=board_name, exact=True).first
            cand.wait_for(state="visible", timeout=3000)
            board_option = cand
        except Exception:
            pass
        # Strategy 2: any element containing exact board name text
        if not board_option:
            try:
                cand = page.locator(f'div[role="button"]:has-text("{board_name}")').first
                cand.wait_for(state="visible", timeout=3000)
                board_option = cand
            except Exception:
                pass
        # Strategy 3: get_by_text fallback
        if not board_option:
            try:
                cand = page.get_by_text(board_name, exact=True).first
                cand.wait_for(state="visible", timeout=3000)
                board_option = cand
            except Exception:
                pass

        if not board_option:
            self._save_debug_artifact("board_option_not_found")
            raise PinterestPosterError(f"Could not find board option: {board_name}")

        board_option.click()
        page.wait_for_timeout(1500)

        # Diagnostic: capture state right before publish
        self._save_debug_artifact("pre_publish_state")

        # --- Publish ---
        logger.info("Clicking publish")
        # Prefer the top-bar Publish button (NOT the board-dropdown's save button)
        publish_btn = None
        try:
            cand = page.get_by_role("button", name="Publish", exact=True).last
            cand.wait_for(state="visible", timeout=4000)
            publish_btn = cand
        except Exception:
            pass
        if not publish_btn:
            publish_btn = self._first_visible(
                [
                    'button:has-text("Publish")',
                    '[data-test-id="board-dropdown-save-button"]',
                    'button[type="submit"]',
                ]
            )
        if not publish_btn:
            self._save_debug_artifact("publish_not_found")
            raise PinterestPosterError("Could not find publish button")
        publish_btn.click()
        page.wait_for_timeout(2000)
        self._save_debug_artifact("post_publish_click")

        # --- Wait for success ---
        # Pinterest 2026 flow: publish click does NOT redirect to /pin/.
        # Instead a bottom toast "Your Pin has been published!" with [View] button appears,
        # and the left sidebar updates "Pin drafts (N)" with item "Publish Complete".
        logger.info("Waiting for publish confirmation")
        confirmed = False
        success_signals = [
            'text=/your pin has been published/i',
            'text=/pin was published/i',
            'text=/pin has been saved/i',
            'text=/publish complete/i',
            'a:has-text("View")',
        ]
        for selector in success_signals:
            try:
                page.wait_for_selector(selector, timeout=10000)
                logger.info(f"Publish confirmed via signal: {selector}")
                confirmed = True
                break
            except PlaywrightTimeoutError:
                continue

        if not confirmed:
            try:
                page.wait_for_url("**/pin/**", timeout=5000)
                confirmed = True
                logger.info("Publish confirmed via URL change")
            except PlaywrightTimeoutError:
                pass

        if not confirmed:
            self._save_debug_artifact("publish_no_confirmation")
            raise PinterestPosterError("Publish clicked but no confirmation seen")

        published_url = page.url
        if "/pin/" not in published_url:
            view_btn = self._first_visible(
                [
                    'a:has-text("View")',
                    'a:has-text("See it now")',
                    'a:has-text("View pin")',
                    'a:has-text("Go to pin")',
                ],
                timeout_ms=5000,
            )
            if view_btn:
                try:
                    view_btn.click()
                    page.wait_for_url("**/pin/**", timeout=10000)
                    published_url = page.url
                except (PlaywrightTimeoutError, Exception) as e:
                    logger.warning(f"View button click did not navigate to pin: {e}")

        if "/pin/" not in published_url:
            logger.info("Falling back to _created profile to find latest pin URL")
            try:
                page.goto("https://www.pinterest.com/vedhs9131/_created/", wait_until="domcontentloaded")
                page.wait_for_timeout(4000)
                latest = page.locator('a[href*="/pin/"]').first
                latest.wait_for(state="attached", timeout=8000)
                href = latest.get_attribute("href")
                if href and "/pin/" in href:
                    published_url = href if href.startswith("http") else f"https://www.pinterest.com{href}"
            except Exception as e:
                logger.warning(f"Created-profile fallback failed: {e}")

        if "/pin/" not in published_url:
            self._save_debug_artifact("no_pin_url")
            raise PinterestPosterError(
                f"Pin posted (toast confirmed) but URL not detected. Last URL: {published_url}"
            )

        logger.info(f"Pin published: {published_url}")
        return published_url

    # --- helpers ---

    def _first_visible(self, selectors: list[str], timeout_ms: int = 4000):
        page = self.page
        deadline = time.time() + (timeout_ms / 1000.0)
        for sel in selectors:
            remaining = max(0, deadline - time.time())
            try:
                loc = page.locator(sel).first
                loc.wait_for(state="visible", timeout=int(remaining * 1000) or 100)
                return loc
            except Exception:
                continue
        return None

    def _fill_first_visible(self, selectors: list[str], value: str) -> bool:
        loc = self._first_visible(selectors, timeout_ms=6000)
        if not loc:
            return False
        return self._fill_locator(loc, value)

    def _fill_locator(self, loc, value: str) -> bool:
        try:
            loc.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            pass
        try:
            loc.click()
            self.page.wait_for_timeout(200)
            loc.fill(value)
            return True
        except Exception:
            try:
                loc.type(value, delay=20)
                return True
            except Exception:
                return False

    def _fill_by_label_or_placeholder(
        self, label: str, placeholders: list[str], value: str, timeout_ms: int = 4000
    ) -> bool:
        page = self.page
        # Strategy 1: accessible label
        try:
            loc = page.get_by_label(label, exact=True).first
            loc.wait_for(state="visible", timeout=timeout_ms)
            if self._fill_locator(loc, value):
                return True
        except Exception:
            pass
        # Strategy 2: placeholders
        for ph in placeholders:
            try:
                loc = page.get_by_placeholder(ph, exact=False).first
                loc.wait_for(state="visible", timeout=timeout_ms // 2)
                if self._fill_locator(loc, value):
                    return True
            except Exception:
                continue
        return False

    def _dismiss_drafts_panel(self) -> None:
        """Close the 'Pin drafts (N)' sidebar if it auto-opened.

        Pinterest 2026-05-12: with accumulated drafts (from earlier publish failures),
        the pin-creation-tool URL auto-opens a left sidebar listing drafts. This
        shifts the right-column layout and empirically interferes with subsequent
        title fill. Click the close (X) button if visible. No-op if absent.
        """
        page = self.page
        candidates = [
            'button[aria-label*="Close pin drafts" i]',
            'button[aria-label="Close" i]:near(:text("Pin drafts"))',
            'div:has-text("Pin drafts") button[aria-label="Close" i]',
            'button:has(svg[aria-label*="dismiss" i])',
        ]
        for sel in candidates:
            try:
                btn = page.locator(sel).first
                if btn.count() > 0 and btn.is_visible(timeout=500):
                    btn.click(force=True, timeout=2000)
                    logger.info(f"Pin drafts panel: dismissed via {sel}")
                    page.wait_for_timeout(800)
                    return
            except Exception:
                continue
        # Fallback: text-based — click an X near "Pin drafts" header
        try:
            heading = page.get_by_text("Pin drafts (", exact=False).first
            if heading.count() > 0:
                # Locate the X button as the heading's sibling in the same panel
                close_btn = heading.locator("xpath=ancestor::*[1]//button").first
                if close_btn.count() > 0:
                    close_btn.click(force=True, timeout=2000)
                    logger.info("Pin drafts panel: dismissed via heading-adjacent button")
                    page.wait_for_timeout(800)
        except Exception:
            pass

    def _fill_title_robust(self, value: str) -> bool:
        """Fill the title input using keystroke events (Pinterest React-controlled).

        .fill() on this React-controlled input silently updates DOM .value but
        does not trigger onChange — Pinterest's React state stays empty and the
        input visually clears on next re-render. Use .type() (keystroke events)
        which React listens to.
        """
        page = self.page
        selector = '#storyboard-selector-title'
        try:
            page.wait_for_selector(selector, state="attached", timeout=15000)
        except PlaywrightTimeoutError:
            logger.warning("Title: selector not attached within 15s")
            return False
        loc = page.locator(selector).first
        try:
            loc.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        # Click with force=True to bypass actionability (which can stall 30s)
        try:
            loc.click(force=True, timeout=5000)
        except Exception as e:
            logger.warning(f"Title: force click failed: {e}; trying coordinate click")
            try:
                box = loc.bounding_box()
                if not box:
                    return False
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            except Exception:
                return False
        page.wait_for_timeout(200)
        page.keyboard.type(value, delay=10)
        page.wait_for_timeout(400)
        # Verify text landed
        try:
            v = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); return el ? el.value : null; }",
                selector,
            )
        except Exception:
            v = None
        if not v or len(v.strip()) < 5:
            logger.warning(f"Title: text did not land (got: {v!r})")
            return False
        return True

    def _fill_description_robust(self, value: str) -> bool:
        """Primary description-fill strategy (Pinterest 2026-05).

        Tactics learned from probe v3:
        - Element exists in DOM at all times after upload (no lazy mount).
        - Element has role="combobox" which causes focus redirect on .focus().
        - Bounding rect is only 19px tall — Playwright's state="visible" can flake.

        Approach:
          1. wait_for_selector(state="attached") — don't rely on visibility heuristic
          2. scroll_into_view_if_needed — push it into the viewport
          3. Locator.click(force=True) — bypass actionability checks; combobox can be flaky
          4. keyboard.type with moderate delay (anti-typing-detection)
          5. Read-back verify via innerText
        """
        page = self.page
        selector = 'div[contenteditable="true"][aria-label="Describe your Pin"]'
        try:
            page.wait_for_selector(selector, state="attached", timeout=30000)
        except PlaywrightTimeoutError:
            logger.warning("Robust: editor selector not attached within 30s")
            return False
        loc = page.locator(selector).first
        try:
            loc.scroll_into_view_if_needed(timeout=3000)
        except Exception as e:
            logger.warning(f"Robust: scroll_into_view warning: {e}")
        # Force click — Pinterest combobox can fail Playwright actionability
        try:
            loc.click(force=True, timeout=5000)
        except Exception as e:
            logger.warning(f"Robust: force click failed: {e}; trying coordinate click")
            try:
                box = loc.bounding_box()
                if not box:
                    logger.warning("Robust: bounding_box returned None")
                    return False
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            except Exception as e2:
                logger.warning(f"Robust: coordinate click also failed: {e2}")
                return False
        page.wait_for_timeout(400)
        page.keyboard.type(value, delay=12)
        page.wait_for_timeout(500)
        # Read-back verify
        try:
            text_landed = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); return !!el && (el.innerText || '').trim().length > 10; }",
                selector,
            )
        except Exception as e:
            logger.warning(f"Robust: verify eval failed: {e}")
            text_landed = False
        if not text_landed:
            logger.warning("Robust: text did not land in description editor")
            return False
        logger.info("Robust description fill succeeded")
        return True

    def _fill_description_via_js(self, value: str) -> bool:
        """Fill Pinterest's Draft.js description editor by JS-focusing then typing.
        Bypasses Playwright's "element not enabled" gate on the comment-editor-container."""
        page = self.page
        try:
            # Scroll into view + focus via DOM API (no Playwright gate)
            focused = page.evaluate("""
            () => {
              const el = document.querySelector('[aria-label="Describe your Pin"][contenteditable="true"]')
                     || document.querySelector('[data-test-id="comment-editor-container"] [contenteditable="true"]')
                     || document.querySelector('.public-DraftEditor-content');
              if (!el) return false;
              el.scrollIntoView({block: 'center'});
              el.focus();
              return true;
            }
            """)
            if not focused:
                logger.warning("JS description focus: no editor element found")
                return False
            page.wait_for_timeout(200)
            # Note: activeElement check removed — Pinterest's role="combobox" wrapper
            # can redirect focus to a parent. Verify success by read-back instead.
            page.keyboard.type(value, delay=10)
            page.wait_for_timeout(400)
            # Verify text landed
            has_text = page.evaluate("""
            () => {
              const el = document.querySelector('[aria-label="Describe your Pin"][contenteditable="true"]');
              return !!el && (el.innerText || '').trim().length > 0;
            }
            """)
            if not has_text:
                logger.warning("JS description fill: text did not appear in editor")
                return False
            return True
        except Exception as e:
            logger.warning(f"JS description fill failed: {e}")
            return False

    def _fill_contenteditable(self, selectors: list[str], value: str) -> bool:
        loc = self._first_visible(selectors, timeout_ms=10000)
        if not loc:
            return False
        try:
            loc.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            pass
        try:
            loc.click()
            self.page.wait_for_timeout(150)
            # contenteditable doesn't support fill() — use keyboard
            self.page.keyboard.type(value, delay=8)
            return True
        except Exception:
            return False
