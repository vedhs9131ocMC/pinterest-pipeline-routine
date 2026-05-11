"""
backfill_motion_pending.py — One-shot script.

For every JSON in data/pending/ that lacks a video_path, render motion MP4
via lib.motion_render and update the JSON with video_path + motion_template.
Skips already-handled slugs (those already in posted/ or queue/).
"""
from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.amazon_product_scraper import scrape_product  # noqa: E402
from lib.motion_render import MotionRenderError, render_motion_pin  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("backfill_motion")

PENDING = ROOT / "data" / "pending"
QUEUE = ROOT / "data" / "queue"
POSTED = ROOT / "data" / "posted"
ASSETS = ROOT / "assets"


def main() -> int:
    if not PENDING.exists():
        log.info("no pending dir, nothing to backfill")
        return 0

    rendered = skipped = failed = 0
    for json_path in sorted(PENDING.glob("*.json")):
        slug = json_path.stem
        try:
            record = json.loads(json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            log.warning(f"{slug}: malformed JSON: {e}")
            failed += 1
            continue

        if record.get("video_path"):
            log.info(f"{slug}: already has video_path, skip")
            skipped += 1
            continue

        # Skip if already posted (avoid clobbering)
        if (POSTED / f"{slug}.json").exists():
            log.info(f"{slug}: already posted, skip")
            skipped += 1
            continue

        asin = record.get("asin")
        if not asin:
            log.warning(f"{slug}: missing asin, skip")
            skipped += 1
            continue

        src_path = ASSETS / f"{slug}-source.jpg"
        if not src_path.exists():
            log.warning(f"{slug}: source image missing at {src_path}, skip")
            failed += 1
            continue

        log.info(f"{slug}: scrape_product({asin})")
        product = scrape_product(asin)
        if product.get("error"):
            log.warning(f"{slug}: scrape failed: {product['error']}")
            failed += 1
            continue

        out_mp4 = ASSETS / f"motion_{slug}.mp4"
        try:
            t0 = time.time()
            info = render_motion_pin(
                product=product,
                slug=slug,
                source_image=src_path,
                output_mp4=out_mp4,
            )
        except MotionRenderError as e:
            log.exception(f"{slug}: motion render failed: {e}")
            failed += 1
            continue

        record["video_path"] = f"assets/motion_{slug}.mp4"
        record["motion_template"] = info["template"]
        record["motion_backfilled_at"] = time.time()
        json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        log.info(f"{slug}: motion OK in {time.time()-t0:.1f}s template={info['template']}")
        rendered += 1

    log.info(f"Done: rendered={rendered} skipped={skipped} failed={failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
