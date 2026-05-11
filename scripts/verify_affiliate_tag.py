"""Verify affiliate tag is preserved through Pinterest's redirect."""
import logging
import sys
from playwright.sync_api import sync_playwright

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

PIN_URL = "https://www.pinterest.com/pin/1123225963423592083"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    context = browser.new_context(storage_state="/root/repos/pinterest-pipeline-routine/data/pinterest_session.json")
    page = context.new_page()

    logger.info(f"Open pin: {PIN_URL}")
    page.goto(PIN_URL, wait_until="domcontentloaded")
    page.wait_for_timeout(4000)

    # Find the "Visit" link or destination href
    visit_link = page.locator('a[rel="nofollow"], a:has-text("Visit"), a[data-test-id*="visit" i]').first
    href = None
    if visit_link.count() > 0:
        href = visit_link.get_attribute("href")
        logger.info(f"Visit link href: {href}")

    # Also extract from og:url or canonical
    og_url = page.locator('meta[property="og:url"]').first
    if og_url.count() > 0:
        logger.info(f"og:url: {og_url.get_attribute('content')}")

    # Look for the actual destination URL in page data
    all_amazon_links = page.locator('a[href*="amazon.com"]').all()
    logger.info(f"Found {len(all_amazon_links)} amazon link(s) on pin page")
    for i, link in enumerate(all_amazon_links):
        h = link.get_attribute("href")
        logger.info(f"  [{i}] {h}")

    # If we have a candidate, follow it and see final URL
    candidate = href if (href and "amazon" in href) else (all_amazon_links[0].get_attribute("href") if all_amazon_links else None)
    if candidate:
        logger.info(f"Following: {candidate}")
        try:
            page2 = context.new_page()
            page2.goto(candidate, wait_until="domcontentloaded", timeout=30000)
            final_url = page2.url
            logger.info(f"Final URL after redirect: {final_url}")
            if "tag=homediy086-20" in final_url:
                logger.info("✅ AFFILIATE TAG PRESERVED")
            else:
                logger.warning(f"⚠️ AFFILIATE TAG NOT IN FINAL URL: {final_url}")
        except Exception as e:
            logger.error(f"Visit failed: {e}")

    browser.close()
