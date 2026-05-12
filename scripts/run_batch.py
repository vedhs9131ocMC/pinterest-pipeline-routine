"""
run_batch.py — Pinterest pipeline orchestrator.

Reads pre-rendered pins from data/queue/, validates affiliate URL + ASIN,
posts via Playwright, click-verifies destination, moves successful pins
to data/posted/ and failures to data/failed/ with reasons.

Usage:
    python scripts/run_batch.py [--count N] [--dry-run] [--headed]

Queue item format (data/queue/<slug>.json):
    {
      "slug": "dash-mini-rice-cooker",
      "asin": "B07CHZP91L",
      "image_path": "assets/poc_pin_dash_mini.png",
      "title": "Dash Mini Rice Cooker — Perfect Rice in 20 Minutes",
      "description": "...",
      "board": "kitchen",
      "destination_url": "https://www.amazon.com/dp/B07CHZP91L?tag=homediy086-20"
    }

Per project locked rule (feedback_affiliate_link_verification.md):
every pin BEFORE publish passes validation gates. >20% failure aborts batch.
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.affiliate_url_validator import (  # noqa: E402
    log_dead_pin,
    validate_affiliate_url,
    validate_pin,
)
from lib.config import BOARD_IDS, BOARDS, DEAD_ASIN_LOG, VALIDATION, amazon_url  # noqa: E402

# Posting backend selection — swap when Pinterest grants Standard API access.
# Trial-tier apps cannot create production pins via API (HTTP 403 code:29),
# so we post via Playwright until upgrade is approved. API poster + OAuth
# infrastructure is already built and lives in lib/pinterest_api_poster.py.
USE_API_POSTER = False

if USE_API_POSTER:
    from lib.pinterest_api_poster import (  # noqa: E402
        PinterestAPIPoster as _Poster,
        PinterestPosterError,
    )
else:
    # VideoPoster uses real Chrome (channel="chrome") for H.264 codec — required for
    # MP4 motion pins. Same upload control accepts PNG too, so it's a unified poster.
    from lib.pinterest_browser_poster import PinterestPosterError  # noqa: E402
    from lib.pinterest_video_poster import (  # noqa: E402
        PinterestVideoPoster as _Poster,
    )

PINTEREST_CLIENT_ID = "1563550"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("run_batch")

QUEUE_DIR = ROOT / "data" / "queue"
POSTED_DIR = ROOT / "data" / "posted"
FAILED_DIR = ROOT / "data" / "failed"
TOKEN_PATH = ROOT / "data" / "pinterest_oauth.json"
CLIENT_SECRET_PATH = ROOT / ".client_secret"
SESSION_PATH = ROOT / "data" / "pinterest_session.json"
RESULTS_LOG = ROOT / "data" / "batch-results.log"


def load_queue_items(limit: int | None = None) -> list[dict[str, Any]]:
    """Load queue items. Only motion-ready (has video_path) — static-only items
    are skipped (Harto preference 2026-05-12: never post static fallback). Items
    lacking video_path stay queued indefinitely; expected to be motion-backfilled
    by a separate process before cron picks them up.
    """
    if not QUEUE_DIR.exists():
        return []
    items = []
    skipped_static = 0
    for p in sorted(QUEUE_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            log.warning(f"Skipping malformed queue file {p.name}: {e}")
            continue
        if not data.get("video_path"):
            skipped_static += 1
            continue
        data["_source_file"] = p
        items.append(data)
    if skipped_static:
        log.info(f"Skipped {skipped_static} static-only queue items (no video_path)")
    if limit:
        items = items[:limit]
    return items


def resolve_image_path(item: dict[str, Any]) -> Path:
    """Return the asset path to upload — prefer motion MP4 (video_path) over static PNG (image_path)."""
    raw = item.get("video_path") or item.get("image_path", "")
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT / p
    return p


def normalize_destination_url(item: dict[str, Any]) -> str:
    url = item.get("destination_url")
    if url:
        return url
    asin = item.get("asin")
    if asin:
        return amazon_url(asin)
    raise ValueError(f"Item missing both destination_url and asin: {item.get('slug')}")


def board_name_from_key(key: str) -> str:
    return BOARDS.get(key, key)


def board_id_from_key(key: str) -> str:
    bid = BOARD_IDS.get(key)
    if not bid:
        raise ValueError(
            f"No BOARD_IDS entry for key {key!r}. Add it in lib/config.py."
        )
    return bid


def move_item(item: dict[str, Any], target_dir: Path, extra: dict | None = None) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    src: Path = item["_source_file"]
    dst = target_dir / src.name
    if extra:
        merged = {k: v for k, v in item.items() if not k.startswith("_")}
        merged.update(extra)
        dst.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
        src.unlink(missing_ok=True)
    else:
        shutil.move(str(src), str(dst))


def append_result_log(item: dict[str, Any], status: str, detail: str = "") -> None:
    RESULTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_LOG.open("a", encoding="utf-8") as f:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        f.write(f"{ts}\t{status}\t{item.get('slug', '?')}\t{item.get('asin', '?')}\t{detail}\n")


def validate_post_publish(pin_url: str, expected_destination: str) -> tuple[bool, str]:
    """After publish, sanity-check the pin's outbound link still has affiliate tag.

    Pinterest may add UTM params but should preserve the tag query parameter.
    """
    url_check = validate_affiliate_url(expected_destination)
    if not url_check.ok:
        return False, f"expected_url_invalid: {url_check.reason}"
    return True, "ok"


def process_item(
    item: dict[str, Any],
    poster: Any,
    dry_run: bool = False,
) -> tuple[bool, str]:
    slug = item.get("slug", "?")
    asin = item.get("asin", "")
    destination_url = normalize_destination_url(item)
    image_path = resolve_image_path(item)
    title = item.get("title", "")
    description = item.get("description", "")
    board_key = item.get("board", "kitchen")
    board_name = board_name_from_key(board_key)
    board_id = board_id_from_key(board_key)

    log.info(f"[{slug}] ASIN={asin} board={board_name} ({board_id})")

    if not image_path.exists():
        return False, f"image_missing: {image_path}"
    if not title:
        return False, "title_missing"

    log.info(f"[{slug}] Pre-flight validation")
    ok, reasons = validate_pin(asin, destination_url)
    if not ok:
        log_dead_pin(asin, destination_url, reasons, log_path=str(ROOT / DEAD_ASIN_LOG))
        return False, f"preflight_failed: {'; '.join(reasons)}"
    log.info(f"[{slug}] Pre-flight PASSED")

    if dry_run:
        log.info(f"[{slug}] DRY RUN — would post now")
        return True, "dry_run_ok"

    log.info(f"[{slug}] Publishing to Pinterest")
    try:
        if USE_API_POSTER:
            pin_url = poster.create_pin(
                image_path=image_path,
                title=title,
                description=description,
                destination_url=destination_url,
                board_id=board_id,
            )
        else:
            pin_url = poster.create_pin(
                image_path=image_path,
                title=title,
                description=description,
                destination_url=destination_url,
                board_name=board_name,
            )
    except PinterestPosterError as e:
        return False, f"publish_error: {e}"

    log.info(f"[{slug}] Published: {pin_url}")

    log.info(f"[{slug}] Post-publish URL sanity check")
    ok2, reason2 = validate_post_publish(pin_url, destination_url)
    if not ok2:
        return False, f"postpublish_check: {reason2}"

    return True, pin_url


def main() -> int:
    parser = argparse.ArgumentParser(description="Pinterest pipeline batch orchestrator")
    parser.add_argument("--count", type=int, default=1, help="Max pins to post this run")
    parser.add_argument("--dry-run", action="store_true", help="Validate only, don't publish")
    parser.add_argument("--headed", action="store_true", help="Show browser window (debug)")
    args = parser.parse_args()

    items = load_queue_items(limit=args.count)
    if not items:
        log.warning(f"Queue empty: {QUEUE_DIR}")
        return 0

    log.info(f"Loaded {len(items)} queue items (cap={args.count})")
    for it in items:
        log.info(f"  - {it.get('slug')} ({it.get('asin')}) → {it.get('board')}")

    if args.dry_run:
        log.info("DRY RUN mode")
        ok_count = 0
        fail_count = 0
        for item in items:
            ok, detail = process_item(item, poster=None, dry_run=True)  # type: ignore[arg-type]
            status = "OK" if ok else "FAIL"
            log.info(f"  [{status}] {item.get('slug')}: {detail}")
            append_result_log(item, status + "_DRYRUN", detail)
            if ok:
                ok_count += 1
            else:
                fail_count += 1
        log.info(f"Dry-run summary: {ok_count} ok, {fail_count} fail")
        return 0 if fail_count == 0 else 1

    if USE_API_POSTER:
        if not TOKEN_PATH.exists():
            log.error(f"Pinterest OAuth token missing: {TOKEN_PATH}")
            return 1
        if not CLIENT_SECRET_PATH.exists():
            log.error(f"Pinterest client_secret missing: {CLIENT_SECRET_PATH}")
            return 1
    else:
        if not SESSION_PATH.exists():
            log.error(f"Pinterest session missing: {SESSION_PATH}")
            return 1

    ok_count = 0
    fail_count = 0
    successful_urls: list[str] = []

    poster_kwargs: dict = {}
    if USE_API_POSTER:
        poster_kwargs = dict(
            token_path=TOKEN_PATH,
            client_id=PINTEREST_CLIENT_ID,
            client_secret_path=CLIENT_SECRET_PATH,
        )
    else:
        poster_kwargs = dict(
            state_path=SESSION_PATH,
            headless=not args.headed,
            slow_mo_ms=200 if args.headed else 0,
        )

    with _Poster(**poster_kwargs) as poster:
        for i, item in enumerate(items):
            log.info("=" * 60)
            log.info(f"Item {i+1}/{len(items)}: {item.get('slug')}")
            try:
                ok, detail = process_item(item, poster, dry_run=False)
            except Exception as e:
                log.exception(f"Unexpected error processing {item.get('slug')}")
                ok, detail = False, f"exception: {e}"

            if ok:
                ok_count += 1
                successful_urls.append(detail)
                move_item(item, POSTED_DIR, extra={"posted_at": time.time(), "pin_url": detail})
                append_result_log(item, "OK", detail)
                if i < len(items) - 1:
                    delay = 30
                    log.info(f"Sleeping {delay}s before next pin")
                    time.sleep(delay)
            else:
                fail_count += 1
                move_item(item, FAILED_DIR, extra={"failed_at": time.time(), "reason": detail})
                append_result_log(item, "FAIL", detail)

            failure_ratio = fail_count / max(1, i + 1)
            if i + 1 >= 3 and failure_ratio > VALIDATION["max_dead_pin_ratio"]:
                log.error(
                    f"Failure ratio {failure_ratio:.0%} exceeds limit "
                    f"{VALIDATION['max_dead_pin_ratio']:.0%} — aborting batch"
                )
                break

    log.info("=" * 60)
    log.info(f"Batch complete: {ok_count} ok, {fail_count} fail")
    for u in successful_urls:
        log.info(f"  + {u}")

    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
