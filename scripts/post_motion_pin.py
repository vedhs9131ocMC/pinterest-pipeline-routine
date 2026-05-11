"""
post_motion_pin.py — Render + post ONE motion pin end-to-end (ad-hoc CLI tool).

Loads a queue record (data/queue/<slug>.json OR data/pending/<slug>.json),
renders the motion MP4 via lib.motion_render, and posts it to Pinterest via
PinterestVideoPoster.

Usage:
    python scripts/post_motion_pin.py <slug>
    python scripts/post_motion_pin.py <slug> --template m5-magazine
    python scripts/post_motion_pin.py <slug> --dry-run   # render only, no post
    python scripts/post_motion_pin.py <slug> --from-pending   # load from data/pending instead of queue

Designed for manual smoke tests + chain debugging. Production batches go
through scripts/run_batch.py.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.amazon_product_scraper import scrape_product  # noqa: E402
from lib.config import BOARDS  # noqa: E402
from lib.motion_render import render_motion_pin  # noqa: E402
from lib.pinterest_video_poster import PinterestVideoPoster  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("post_motion_pin")


def _board_full_name(board_key: str) -> str:
    """Resolve 'kitchen' -> 'Kitchen Finds', etc., via lib.config.BOARDS if available."""
    if not isinstance(BOARDS, dict):
        return board_key
    entry = BOARDS.get(board_key)
    if isinstance(entry, dict):
        return entry.get("name") or entry.get("display") or board_key
    if isinstance(entry, str):
        return entry
    return board_key


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("slug", help="pin slug (basename of JSON in data/queue or data/pending)")
    p.add_argument("--template", default=None, help="force a specific motion template")
    p.add_argument("--dry-run", action="store_true", help="render MP4 only, do not post")
    p.add_argument("--from-pending", action="store_true", help="load JSON from data/pending instead of data/queue")
    p.add_argument("--skip-render", action="store_true", help="reuse existing motion_<slug>.mp4 if present")
    args = p.parse_args()

    slug = args.slug
    source_dir = ROOT / "data" / ("pending" if args.from_pending else "queue")
    json_path = source_dir / f"{slug}.json"
    if not json_path.exists():
        log.error(f"no queue/pending JSON for slug={slug}: {json_path}")
        return 2
    record = json.loads(json_path.read_text(encoding="utf-8"))
    asin = record.get("asin")
    if not asin:
        log.error(f"record missing asin: {record}")
        return 2

    source_image = ROOT / "assets" / f"{slug}-source.jpg"
    if not source_image.exists():
        log.warning(f"source image missing: {source_image} — scraping product for image")

    log.info(f"scrape_product({asin}) for motion context")
    product = scrape_product(asin)
    if product.get("error"):
        log.error(f"scrape failed: {product['error']}")
        return 3

    # Need a source image. If missing locally, download primary.
    if not source_image.exists():
        from urllib.parse import urlparse
        import requests
        images = product.get("images") or []
        if not images:
            log.error("no source image in product")
            return 3
        url = images[0]
        log.info(f"downloading source: {url}")
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        source_image.parent.mkdir(parents=True, exist_ok=True)
        source_image.write_bytes(r.content)

    # Render (skip if --skip-render and MP4 already exists)
    out_mp4 = ROOT / "assets" / f"motion_{slug}.mp4"
    if args.skip_render and out_mp4.exists():
        log.info(f"--skip-render: reusing existing {out_mp4} ({out_mp4.stat().st_size} bytes)")
        render_info = {"template": "(cached)", "mp4_path": str(out_mp4)}
    else:
        log.info(f"render_motion_pin → {out_mp4}")
        render_info = render_motion_pin(
            product=product,
            slug=slug,
            source_image=source_image,
            output_mp4=out_mp4,
            template_choice=args.template,
        )
        log.info(f"rendered: template={render_info['template']} mp4={render_info['mp4_path']}")

    if args.dry_run:
        log.info("--dry-run set, skipping post")
        return 0

    # Post via VideoPoster
    board_key = record.get("board", "kitchen")
    board_name = _board_full_name(board_key)
    pin_data = {
        "image_path": str(out_mp4),  # VideoPoster passes mp4 through same upload control
        "title": record.get("title", "")[:80],
        "description": record.get("description", ""),
        "destination_url": record.get("destination_url", ""),
        "board_name": board_name,
    }
    session_path = ROOT / "data" / "pinterest_session.json"
    debug_dir = ROOT / "data" / "debug" / f"motion_post_{slug}_{int(time.time())}"

    log.info(f"PinterestVideoPoster: posting to '{board_name}'")
    with PinterestVideoPoster(
        state_path=session_path,
        headless=True,
        debug_dir=debug_dir,
    ) as poster:
        pin_url = poster.create_pin(**pin_data)
    log.info(f"PUBLISHED: {pin_url}")

    # Record posted
    posted_dir = ROOT / "data" / "posted"
    posted_dir.mkdir(parents=True, exist_ok=True)
    record["posted_at"] = time.time()
    record["pin_url"] = pin_url
    record["motion_template"] = render_info["template"]
    record["video_path"] = f"assets/motion_{slug}.mp4"
    (posted_dir / f"{slug}.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    log.info(f"posted record written: {posted_dir / (slug + '.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
