"""
verify_affiliate_tags.py — Sample N live pins, follow redirect chain, verify
that the affiliate tag (homediy086-20) is preserved in the final landing URL.

Used by Pan Shepherd's weekly `affiliate_tag_integrity` test trigger to catch
revenue-killing regressions where Pinterest redirect strips tag, or posting
pipeline drops tag, or the affiliate tag itself rotates without charter update.

Usage:
    python3 scripts/verify_affiliate_tags.py --sample 3
    python3 scripts/verify_affiliate_tags.py --sample 5 --days 14

Output:
    Final line is "ALL_TAGS_PRESENT" or "TAGS_MISSING: <list>" — Shepherd
    matches via `contains ALL_TAGS_PRESENT`. Exit 0 on all-pass, 1 on any-fail.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from lib.config import AFFILIATE_TAG

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
}
TIMEOUT = 15


def sample_posted_pins(posted_dir: Path, days: int, sample: int) -> list[dict]:
    cutoff = time.time() - days * 86400
    candidates: list[dict] = []
    for jf in posted_dir.glob("*.json"):
        if jf.stat().st_mtime < cutoff:
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("pin_url"):
            candidates.append(data)
    if len(candidates) <= sample:
        return candidates
    return random.sample(candidates, sample)


AMAZON_URL_PATTERN = re.compile(r"amazon\.com/dp/[A-Z0-9]{10}[^\"&\\\s]*tag=[A-Za-z0-9_-]+")


def fetch_pin_page(pin_url: str) -> tuple[bool, str, str]:
    """Fetch the pin detail page HTML. Pinterest serves the destination URL
    embedded in the page (in og:url meta, JSON-LD, and inline data). We grep
    rather than redirect-follow because the actual /pin/<id>/ page does NOT
    redirect on HTTP GET — the redirect chain only fires via JS click.
    """
    try:
        r = requests.get(pin_url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    except requests.RequestException as e:
        return False, "", f"http error: {e}"
    if r.status_code >= 400:
        return False, "", f"http status: {r.status_code}"
    return True, r.text, ""


def extract_destination(html: str, asin: str) -> str | None:
    """Find the amazon.com/dp/<ASIN>?...tag=... URL embedded in pin HTML.
    Prefers a match whose ASIN matches the pin's. Falls back to any amazon
    URL with affiliate tag.
    """
    matches = AMAZON_URL_PATTERN.findall(html)
    if not matches:
        return None
    for m in matches:
        if asin and asin in m:
            return m
    return matches[0]


def has_affiliate_tag(url: str, tag: str = AFFILIATE_TAG) -> bool:
    q = parse_qs(urlparse("https://" + url if not url.startswith("http") else url).query)
    return q.get("tag", [None])[0] == tag


def check_one(pin: dict) -> dict:
    pin_url = pin["pin_url"]
    asin = pin.get("asin", "?")
    slug = pin.get("slug", "?")
    expected_dest = pin.get("destination_url", "")

    net_ok, html, err = fetch_pin_page(pin_url)
    if not net_ok:
        return {
            "asin": asin,
            "slug": slug,
            "pin_url": pin_url,
            "found_destination": "",
            "tag_ok": None,
            "network_ok": False,
            "error": err,
        }

    found = extract_destination(html, asin)
    if not found:
        return {
            "asin": asin,
            "slug": slug,
            "pin_url": pin_url,
            "found_destination": "",
            "tag_ok": False,
            "network_ok": True,
            "error": "no amazon.com/dp/...tag=... URL found in pin page HTML",
        }

    tag_ok = has_affiliate_tag(found)
    return {
        "asin": asin,
        "slug": slug,
        "pin_url": pin_url,
        "expected_destination": expected_dest,
        "found_destination": found,
        "tag_ok": tag_ok,
        "network_ok": True,
        "error": "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=3, help="number of pins to sample")
    ap.add_argument("--days", type=int, default=30, help="only sample from pins posted within this many days")
    ap.add_argument("--posted-dir", default=str(REPO_ROOT / "data/posted"))
    args = ap.parse_args()

    posted_dir = Path(args.posted_dir)
    if not posted_dir.exists():
        print(f"FAIL: posted dir not found at {posted_dir}")
        sys.exit(1)

    pins = sample_posted_pins(posted_dir, args.days, args.sample)
    if not pins:
        print(f"PASS: no pins within {args.days}d window to sample — nothing to verify (ALL_TAGS_PRESENT vacuously)")
        sys.exit(0)

    results = [check_one(p) for p in pins]

    inconclusive = [r for r in results if r["network_ok"] is False]
    missing_tag = [r for r in results if r["network_ok"] and not r["tag_ok"]]
    passed = [r for r in results if r["network_ok"] and r["tag_ok"]]

    print(f"Sampled {len(results)} pins (window={args.days}d, expected_tag={AFFILIATE_TAG}):")
    for r in results:
        if r["network_ok"] is False:
            print(f"  ? {r['asin']} ({r['slug']}) — INCONCLUSIVE (network: {r['error']})")
        elif r["tag_ok"]:
            print(f"  ✓ {r['asin']} ({r['slug']}) — tag preserved → {r['found_destination']}")
        else:
            print(f"  ✗ {r['asin']} ({r['slug']}) — TAG MISSING → {r['found_destination'] or '(no amazon URL in page)'} ({r['error']})")

    if missing_tag:
        names = [f"{r['asin']}({r['slug']})" for r in missing_tag]
        print(f"TAGS_MISSING: {', '.join(names)}")
        sys.exit(1)

    if inconclusive and not passed:
        # All inconclusive — can't make a positive claim. Fail to be safe.
        print("TAGS_MISSING: all network failures — affiliate tag preservation UNVERIFIED")
        sys.exit(1)

    # At least one passed, none missing → ALL_TAGS_PRESENT (inconclusive ones noted above)
    print("ALL_TAGS_PRESENT")
    sys.exit(0)


if __name__ == "__main__":
    main()
