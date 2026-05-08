"""
daily_content_gen.py — Pinterest pipeline queue replenisher.

Runs nightly at 22:00 WIB. Pulls today's category best-sellers from Amazon
zgbs page, scores + filters, scrapes product detail per candidate, validates
affiliate URL, downloads image, renders pin PNG, writes pending JSON for
MC PWA approval.

Output:
  data/pending/<slug>.json
  assets/pin_<slug>.png
  assets/<slug>-source.jpg

Per SOP_pinterest_pipeline.md.
"""
from __future__ import annotations

import json
import logging
import math
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.affiliate_url_validator import (  # noqa: E402
    log_dead_pin,
    validate_pin,
)
from lib.amazon_product_scraper import scrape_product  # noqa: E402
from lib.config import (  # noqa: E402
    DEAD_ASIN_LOG,
    amazon_url,
)
from lib.keyword_rotation import todays_category  # noqa: E402
from lib.render import render_pin  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("daily_content_gen")

ASSETS = ROOT / "assets"
PENDING = ROOT / "data" / "pending"
QUEUE = ROOT / "data" / "queue"
POSTED = ROOT / "data" / "posted"
FAILED = ROOT / "data" / "failed"
REJECTED = ROOT / "data" / "rejected"
TEMPLATE_DIR = ROOT / "templates" / "style_1_budget"
HEARTBEAT = Path("/var/log/pinterest-pipeline/content-gen-heartbeat.log")

MIN_RATING = 4.3
MIN_REVIEWS = 1000
TARGET_PINS_PER_RUN = 5
SCRAPE_LIMIT = 20

ZGBS_URLS = {
    "kitchen": "https://www.amazon.com/Best-Sellers-Kitchen-Dining/zgbs/kitchen/",
    "home_diy": "https://www.amazon.com/Best-Sellers-Tools-Home-Improvement/zgbs/hi/",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Cookie": "i18n-prefs=USD; lc-main=en_US",
}


def slugify(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^\w\s-]", "", text.lower())
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    return s[:max_len].rstrip("-")


def already_handled(slug: str) -> bool:
    """Skip if pin already in pending/queue/posted/failed/rejected."""
    for d in (PENDING, QUEUE, POSTED, FAILED, REJECTED):
        if (d / f"{slug}.json").exists():
            return True
    return False


def fetch_zgbs_asins(category: str, limit: int = SCRAPE_LIMIT) -> list[str]:
    url = ZGBS_URLS.get(category)
    if not url:
        log.error(f"No zgbs URL for category={category}")
        return []

    log.info(f"Fetching {url}")
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
    except Exception as e:
        log.error(f"zgbs fetch failed: {e}")
        return []
    if resp.status_code != 200:
        log.error(f"zgbs HTTP {resp.status_code}")
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    items = soup.select("div.zg-grid-general-faceout")
    asins: list[str] = []
    seen = set()
    for it in items:
        ah = it.select_one('a[href*="/dp/"]')
        if not ah:
            continue
        href = ah.get("href", "")
        if "/dp/" not in href:
            continue
        asin = href.split("/dp/")[1].split("/")[0].split("?")[0]
        if not asin or asin in seen or len(asin) < 10:
            continue
        seen.add(asin)
        asins.append(asin)
        if len(asins) >= limit:
            break
    log.info(f"zgbs returned {len(asins)} ASINs for category={category}")
    return asins


def coerce_float(v: Any) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"[\d.]+", v.replace(",", ""))
        if m:
            try:
                return float(m.group())
            except ValueError:
                pass
    return 0.0


def coerce_int(v: Any) -> int:
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        m = re.search(r"\d[\d,]*", v)
        if m:
            try:
                return int(m.group().replace(",", ""))
            except ValueError:
                pass
    if isinstance(v, float):
        return int(v)
    return 0


def score(rating: float, reviews: int) -> float:
    if rating <= 0 or reviews <= 0:
        return 0.0
    return rating * math.log(reviews)


def download_image(url: str, dest: Path, timeout: int = 30) -> bool:
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": HEADERS["User-Agent"]})
        if resp.status_code != 200 or not resp.content:
            log.warning(f"image download {url} -> HTTP {resp.status_code}")
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        return True
    except Exception as e:
        log.warning(f"image download {url} failed: {e}")
        return False


def build_template_context(product: dict) -> dict[str, Any]:
    title = product.get("title") or ""
    headline = title[:80]
    rating = coerce_float(product.get("rating"))
    review_count = coerce_int(product.get("review_count"))
    price = coerce_float(product.get("price"))

    features = product.get("features") or []
    if not features:
        parts = re.split(r"[,—-]", title)
        features = [p.strip() for p in parts if p.strip()][:5]
    selling_points = [f[:60].rstrip(".") for f in features[:6]]
    while len(selling_points) < 4:
        selling_points.append("Top-rated buyer favorite")

    return {
        "headline": headline,
        "subheadline": f"{rating}★ • {review_count:,}+ reviews" if review_count else f"{rating}★",
        "price": f"${price:.2f}" if price else "",
        "rating": rating,
        "review_count": review_count,
        "brand": product.get("brand") or "",
        "selling_points": selling_points,
        "badge_text": "Editor's Pick",
        "cta_text": "Tap for details",
    }


def build_description(product: dict, category: str) -> str:
    title_short = (product.get("title") or "")[:80]
    rating = coerce_float(product.get("rating"))
    reviews = coerce_int(product.get("review_count"))
    hashtags = {
        "kitchen": "#KitchenFinds #KitchenGadgets #Cooking #MealPrep #BakingTools",
        "home_diy": "#HomeDIY #DIYTools #Workshop #ToolHack #HomeImprovement",
    }.get(category, "#Amazon")
    reviews_str = f"{reviews:,}+ reviews" if reviews else "trusted by buyers"
    return (
        f"{title_short}. {rating}★ from {reviews_str}. "
        f"Tap pin to see details on Amazon. {hashtags}"
    )


def render_one(asin: str, category: str) -> dict | None:
    log.info(f"  scrape_product({asin})")
    product = scrape_product(asin)
    if product.get("error"):
        log.warning(f"  scrape failed: {product['error']}")
        return None

    title = product.get("title") or ""
    if not title:
        log.warning("  no title, skip")
        return None

    rating = coerce_float(product.get("rating"))
    reviews = coerce_int(product.get("review_count"))
    if rating < MIN_RATING or reviews < MIN_REVIEWS:
        log.info(f"  skip {asin}: rating={rating} reviews={reviews} below threshold")
        return None

    slug = slugify(title)
    if not slug:
        log.warning(f"  slug empty for asin={asin}")
        return None

    if already_handled(slug):
        log.info(f"  slug={slug} already handled, skip")
        return None

    destination_url = amazon_url(asin)
    log.info(f"  validate_pin({asin})")
    ok, reasons = validate_pin(asin, destination_url)
    if not ok:
        log_dead_pin(asin, destination_url, reasons, log_path=str(ROOT / DEAD_ASIN_LOG))
        log.warning(f"  validate failed: {'; '.join(reasons)}")
        return None

    images = product.get("images") or []
    image_url = images[0] if images else None
    if not image_url:
        log.warning("  no product image, skip")
        return None

    src_path = ASSETS / f"{slug}-source.jpg"
    if not download_image(image_url, src_path):
        return None

    out_png = ASSETS / f"pin_{slug}.png"
    context = build_template_context(product)
    log.info(f"  render_pin -> {out_png}")
    try:
        render_pin(
            template_dir=TEMPLATE_DIR,
            context=context,
            output_path=out_png,
            product_image_path=src_path,
        )
    except Exception as e:
        log.exception(f"  render failed: {e}")
        return None

    description = build_description(product, category)
    pending_record = {
        "slug": slug,
        "asin": asin,
        "image_path": f"assets/pin_{slug}.png",
        "title": context["headline"],
        "description": description,
        "board": category,
        "destination_url": destination_url,
        "generated_at": time.time(),
    }
    out_json = PENDING / f"{slug}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(pending_record, indent=2, ensure_ascii=False))
    log.info(f"  PENDING written: {out_json.name}")
    return pending_record


def heartbeat(line: str) -> None:
    HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
    with HEARTBEAT.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {line}\n")


def main() -> int:
    heartbeat("start")
    category = todays_category()
    log.info(f"Today: category={category}")

    asins = fetch_zgbs_asins(category, limit=SCRAPE_LIMIT)
    if not asins:
        log.error("zgbs returned no ASINs")
        heartbeat("fail: empty zgbs")
        return 1

    rendered = 0
    failed = 0
    for asin in asins:
        if rendered >= TARGET_PINS_PER_RUN:
            break
        rec = render_one(asin, category)
        if rec:
            rendered += 1
        else:
            failed += 1
        time.sleep(random.uniform(2, 4))

    log.info(f"Done: {rendered} rendered, {failed} skipped/failed (of {len(asins)} candidates)")
    heartbeat(f"ok: rendered={rendered} failed={failed}")
    return 0 if rendered > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
