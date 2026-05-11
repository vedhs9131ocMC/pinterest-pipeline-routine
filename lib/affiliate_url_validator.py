"""
affiliate_url_validator.py — pre-flight validation for Pinterest affiliate pins.

Per project locked rule (2026-04-26 night, see feedback_affiliate_link_verification.md):
every pin BEFORE publish must pass these gates. Failure = skip + log to dead-asins.log.

Functions:
    validate_asin_live(asin) -> ValidationResult
    validate_affiliate_url(url) -> ValidationResult
    validate_pin(asin, url) -> tuple[bool, list[str]]
"""
from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

from lib.config import AFFILIATE_TAG, VALIDATION

log = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
]

DEAD_PAGE_MARKERS = [
    "Sorry! We couldn't find that page",
    "Sorry, we couldn't find that page",
    "Looking for something?",
    "Dogs of Amazon",
    "Page Not Found",
]

ASIN_PATTERN = re.compile(r"^[A-Z0-9]{10}$")


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""
    detail: dict | None = None


def _amazon_headers() -> dict:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": "https://www.google.com/",
        "Cookie": "i18n-prefs=USD; lc-main=en_US",
    }


def validate_asin_live(asin: str) -> ValidationResult:
    """HTTP GET amazon.com/dp/<ASIN>, assert 200 + product title parseable + not delisted."""
    if not asin or not ASIN_PATTERN.match(asin):
        return ValidationResult(False, f"invalid_asin_format: {asin!r}")

    url = f"https://www.amazon.com/dp/{asin}"
    try:
        r = requests.get(
            url,
            headers=_amazon_headers(),
            timeout=VALIDATION["asin_check_timeout_sec"],
            allow_redirects=True,
        )
    except requests.RequestException as e:
        return ValidationResult(False, f"http_error: {e}")

    if r.status_code != 200:
        return ValidationResult(False, f"http_status_{r.status_code}")

    body = r.text

    for marker in DEAD_PAGE_MARKERS:
        if marker in body:
            return ValidationResult(False, f"delisted: {marker!r}", {"asin": asin})

    soup = BeautifulSoup(body, "lxml")
    title_el = soup.select_one("#productTitle")
    if not title_el:
        return ValidationResult(False, "no_product_title", {"asin": asin})
    title = title_el.get_text(strip=True)
    if not title:
        return ValidationResult(False, "empty_product_title", {"asin": asin})

    return ValidationResult(True, "ok", {"asin": asin, "title": title})


def validate_affiliate_url(url: str) -> ValidationResult:
    """Assert URL contains affiliate tag matching AFFILIATE_TAG."""
    if not url:
        return ValidationResult(False, "empty_url")

    parsed = urlparse(url)
    if parsed.netloc not in ("www.amazon.com", "amazon.com"):
        return ValidationResult(False, f"non_amazon_host: {parsed.netloc}")

    qs = parse_qs(parsed.query)
    tag = qs.get("tag", [None])[0]
    if not tag:
        return ValidationResult(False, "missing_tag_param")
    if tag != AFFILIATE_TAG:
        return ValidationResult(False, f"wrong_tag: {tag!r} != {AFFILIATE_TAG!r}")

    m = re.search(r"/dp/([A-Z0-9]{10})", parsed.path)
    if not m:
        return ValidationResult(False, "no_asin_in_path")
    asin = m.group(1)

    return ValidationResult(True, "ok", {"asin": asin, "tag": tag})


def validate_pin(asin: str, destination_url: str) -> tuple[bool, list[str]]:
    """Run both gates. Returns (ok, failure_reasons)."""
    reasons: list[str] = []

    url_result = validate_affiliate_url(destination_url)
    if not url_result.ok:
        reasons.append(f"url_check: {url_result.reason}")

    asin_result = validate_asin_live(asin)
    if not asin_result.ok:
        reasons.append(f"asin_check: {asin_result.reason}")

    return (len(reasons) == 0, reasons)


def log_dead_pin(asin: str, url: str, reasons: list[str], log_path: Optional[str] = None) -> None:
    """Append failed pin to dead-asins log for human review."""
    from pathlib import Path
    target = Path(log_path or "data/dead-asins.log")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as f:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        f.write(f"{ts}\t{asin}\t{url}\t{'; '.join(reasons)}\n")


def revalidate_posted(days: int = 30, posted_dir: str = "data/posted", log_path: str = "data/dead-asins.log") -> bool:
    """Revalidate ASINs of pins posted within the last `days` days.

    For each posted/*.json file with mtime within window, run validate_asin_live(asin).
    Dead ASINs get appended to dead-asins.log with the pin_url for archival lookup.

    Returns:
        True  → all sampled ASINs still live (or no posted files in window)
        False → at least one dead ASIN found and logged

    Used by Pan Shepherd's weekly `asin_revalidation` health_check.
    Shepherd treats False as failure → escalates to MC with "N dead pins need archiving"
    (Pinterest API trial pending blocks programmatic archive; manual archive via UI).
    """
    import json
    from pathlib import Path
    posted = Path(posted_dir)
    if not posted.exists():
        log.info("revalidate_posted: %s does not exist, nothing to check", posted)
        return True

    cutoff = time.time() - days * 86400
    dead_count = 0
    checked = 0

    for jf in sorted(posted.glob("*.json")):
        if jf.stat().st_mtime < cutoff:
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("revalidate_posted: skip %s (parse error: %s)", jf.name, e)
            continue

        asin = data.get("asin")
        pin_url = data.get("pin_url", "")
        dest_url = data.get("destination_url", "")
        if not asin:
            continue
        checked += 1

        result = validate_asin_live(asin)
        if not result.ok:
            dead_count += 1
            log.warning("revalidate_posted: DEAD %s (pin=%s reason=%s)", asin, pin_url, result.reason)
            log_dead_pin(asin, dest_url or pin_url, [f"revalidate_posted: {result.reason}", f"pin_url: {pin_url}"], log_path=log_path)
        else:
            log.info("revalidate_posted: live  %s", asin)

    log.info("revalidate_posted: checked %d posted pins (window=%dd), dead=%d", checked, days, dead_count)
    return dead_count == 0


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    test_cases = [
        ("B07CHZP91L", "https://www.amazon.com/dp/B07CHZP91L?tag=homediy086-20"),
        ("B01CR5LFZK", "https://www.amazon.com/dp/B01CR5LFZK?tag=homediy086-20"),
        ("B07CHZP91L", "https://www.amazon.com/dp/B07CHZP91L"),
        ("B07CHZP91L", "https://www.amazon.com/dp/B07CHZP91L?tag=wrong-tag-20"),
    ]

    if len(sys.argv) > 1:
        asin = sys.argv[1]
        url = sys.argv[2] if len(sys.argv) > 2 else f"https://www.amazon.com/dp/{asin}?tag={AFFILIATE_TAG}"
        ok, reasons = validate_pin(asin, url)
        print(f"{asin}\t{url}\t{'OK' if ok else 'FAIL'}\t{reasons}")
    else:
        for asin, url in test_cases:
            ok, reasons = validate_pin(asin, url)
            status = "PASS" if ok else "FAIL"
            print(f"[{status}] {asin} | {url}")
            if reasons:
                for r in reasons:
                    print(f"    - {r}")
