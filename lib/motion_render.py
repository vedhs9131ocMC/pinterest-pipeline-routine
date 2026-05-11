"""
motion_render.py — Render a HyperFrames motion pin (MP4) from a queue record.

Flow:
  1. Random.choice from STRIKE_SAFE_TEMPLATES (no fake-discount risk).
  2. Copy template folder to /tmp/render-<slug>/.
  3. Copy product photo to /tmp/render-<slug>/assets/product.jpg.
  4. Substitute Jinja2 vars in index.html (and any composition HTML).
  5. Run `npx --yes hyperframes@0.5.3 render` inside the scratch dir.
  6. Move the produced MP4 to a permanent location and return its path.

Why only STRIKE_SAFE_TEMPLATES for now: m1/m4/m6/m8/m9 reference strike_price +
savings_pct, but Amazon scraper today only captures current price, not list_price.
Inventing a strike risks misleading ads. m5 (magazine) and m10 (anime-cute) skip
strike entirely — safe to ship today. Expand to all 7 templates after scraper
extracts list_price.
"""
from __future__ import annotations

import logging
import random
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates" / "motion"

# Templates that do NOT reference strike_price or savings_pct.
# See README in templates/motion/. Expand after Amazon scraper extracts list_price.
STRIKE_SAFE_TEMPLATES = ["m5-magazine", "m10-anime-cute"]

# Full inventory (for future use once list_price scraping lands).
ALL_TEMPLATES = [
    "m1-kraft-editorial",
    "m4-glass-dark",
    "m5-magazine",
    "m6-kraft-botanical",
    "m8-risograph",
    "m9-shopee",
    "m10-anime-cute",
]


class MotionRenderError(Exception):
    pass


def _format_review_count_short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}m".replace(".0m", "m")
    if n >= 1_000:
        return f"{n // 1_000}k"
    return str(n)


def _format_review_count_long(n: int) -> str:
    return f"{n:,}"


def _split_price(price: float | None) -> tuple[str, str]:
    if not price or price <= 0:
        return "—", "—"
    whole = int(price)
    cents = round((price - whole) * 100)
    return str(whole), f"{cents:02d}"


_SIZE_PATTERNS = [
    r"\b(\d+\.?\d*)\s*(kg|lb|oz|g|ml|l)\b",
    r"\b(\d+\.?\d*)[-\s]?(inch|in|\")\b",
    r"\b(\d+\.?\d*)\s*(qt|gal|fl\s?oz|cup)\b",
    r"\b(\d+\s?w)\b",
]


def _extract_size_label(title: str) -> str:
    title_low = title.lower()
    for pat in _SIZE_PATTERNS:
        m = re.search(pat, title_low)
        if m:
            return m.group(0).replace(" ", "").upper().replace('"', "IN")
    # fallback: pick first numeric token
    m = re.search(r"\b(\d+)\b", title)
    if m:
        return m.group(0)
    return "TOP"


def build_motion_context(product: dict[str, Any], slug: str) -> dict[str, Any]:
    """Build template context for any motion template (superset of all vars)."""
    title = (product.get("title") or "").strip()
    rating_raw = product.get("rating")
    try:
        rating = float(rating_raw) if rating_raw is not None else 4.5
    except (TypeError, ValueError):
        rating = 4.5

    review_raw = product.get("review_count")
    try:
        review_count = int(review_raw) if review_raw is not None else 0
    except (TypeError, ValueError):
        review_count = 0

    price_raw = product.get("price")
    try:
        price_f = float(price_raw) if price_raw is not None else 0.0
    except (TypeError, ValueError):
        price_f = 0.0

    brand = (product.get("brand") or "").strip()
    features_raw = product.get("features") or []
    features = [f.strip() for f in features_raw if f and isinstance(f, str)][:4]
    # short pill labels — uppercase, trimmed to 18 chars
    features_short = [re.sub(r"\s+", " ", f)[:18].upper().rstrip(".").rstrip() for f in features]
    while len(features_short) < 4:
        features_short.append("BUYER FAVORITE")

    price_dollars, price_cents = _split_price(price_f)
    review_short = _format_review_count_short(review_count) if review_count else "many"
    review_long = _format_review_count_long(review_count) if review_count else "many"

    size_label = _extract_size_label(title)

    # product_short_name: brand + first noun
    if brand:
        first_word = (title.split()[0] if title else "").strip(",.")
        product_short_name = f"{brand} {size_label}".strip() if size_label != "TOP" else brand
    else:
        product_short_name = " ".join(title.split()[:2])

    # product_subline: combine top 2 features lower-cased
    if features:
        product_subline = " · ".join(f.lower() for f in features[:2])
    else:
        product_subline = "tested in real kitchens"

    # strike_price + savings_pct: fabricated for templates that need them.
    # MotionRenderer caller decides whether to use strike-requiring template.
    strike_price = f"{price_f * 1.4:.2f}" if price_f else ""
    savings_pct = "30" if price_f else ""

    return {
        "image_path": "assets/product.jpg",
        "price_dollars": price_dollars,
        "price_cents": price_cents,
        "strike_price": strike_price,
        "savings_pct": savings_pct,
        "rating": f"{rating:.1f}",
        "review_count_short": review_short,
        "review_count_long": review_long,
        "features": features_short,
        "size_label": size_label,
        "product_short_name": product_short_name,
        "product_subline": product_subline,
    }


def _render_jinja_in_html(html_path: Path, context: dict[str, Any]) -> None:
    """Render Jinja vars in an HTML file in place."""
    env = Environment(
        loader=FileSystemLoader(str(html_path.parent)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    tmpl = env.get_template(html_path.name)
    rendered = tmpl.render(**context)
    html_path.write_text(rendered, encoding="utf-8")


def _run_hyperframes_render(scratch_dir: Path, timeout_s: int = 480) -> Path:
    """Run npx hyperframes render in scratch_dir. Returns path to produced MP4."""
    renders_dir = scratch_dir / "renders"
    renders_dir.mkdir(exist_ok=True)
    before = {p.name for p in renders_dir.glob("*.mp4")}

    cmd = ["npx", "--yes", "hyperframes@0.5.3", "render"]
    logger.info(f"Running hyperframes render in {scratch_dir} (timeout={timeout_s}s) ...")
    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(scratch_dir),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as e:
        raise MotionRenderError(f"hyperframes render timeout after {timeout_s}s") from e
    duration = time.time() - started
    logger.info(f"hyperframes render exited rc={proc.returncode} in {duration:.1f}s")
    if proc.returncode != 0:
        logger.error(f"hyperframes stdout: {proc.stdout[-2000:]}")
        logger.error(f"hyperframes stderr: {proc.stderr[-2000:]}")
        raise MotionRenderError(f"hyperframes render failed rc={proc.returncode}")

    after = {p.name for p in renders_dir.glob("*.mp4")}
    new = after - before
    if not new:
        logger.error(f"hyperframes stdout: {proc.stdout[-2000:]}")
        raise MotionRenderError("hyperframes render produced no new MP4")
    # newest MP4 by mtime
    candidates = sorted(
        (renders_dir / n for n in new),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0]


def render_motion_pin(
    *,
    product: dict[str, Any],
    slug: str,
    source_image: Path,
    output_mp4: Path,
    template_choice: str | None = None,
    template_pool: list[str] | None = None,
) -> dict[str, Any]:
    """
    Render a motion pin video for `slug`. Returns dict with chosen template + mp4 path + context.

    `source_image` will be copied to scratch as assets/product.jpg.
    `output_mp4` is the permanent destination — directory will be created if needed.
    """
    pool = template_pool or STRIKE_SAFE_TEMPLATES
    chosen = template_choice or random.choice(pool)
    template_dir = TEMPLATES_DIR / chosen
    if not template_dir.exists():
        raise MotionRenderError(f"template not found: {template_dir}")

    scratch = Path(f"/tmp/motion-render-{slug}-{int(time.time())}")
    if scratch.exists():
        shutil.rmtree(scratch)
    shutil.copytree(template_dir, scratch)

    # copy product photo
    assets_dir = scratch / "assets"
    assets_dir.mkdir(exist_ok=True)
    photo_dest = assets_dir / "product.jpg"
    shutil.copy2(source_image, photo_dest)
    logger.info(f"motion[{chosen}]: scratch={scratch} photo={photo_dest.name}")

    # substitute Jinja in index.html
    context = build_motion_context(product, slug)
    index_html = scratch / "index.html"
    if not index_html.exists():
        raise MotionRenderError(f"index.html missing in template {chosen}")
    _render_jinja_in_html(index_html, context)

    # also render any compositions/*.html (multi-scene templates)
    comps_dir = scratch / "compositions"
    if comps_dir.exists():
        for html in comps_dir.glob("*.html"):
            try:
                _render_jinja_in_html(html, context)
            except Exception as e:
                logger.warning(f"composition jinja-render skipped for {html.name}: {e}")

    # render
    try:
        mp4 = _run_hyperframes_render(scratch)
    finally:
        # keep scratch around on failure for debug (caller can inspect)
        pass

    # move to permanent dest
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    if output_mp4.exists():
        output_mp4.unlink()
    shutil.copy2(mp4, output_mp4)
    logger.info(f"motion[{chosen}]: mp4 -> {output_mp4} ({output_mp4.stat().st_size} bytes)")

    # cleanup scratch on success
    shutil.rmtree(scratch, ignore_errors=True)

    return {
        "template": chosen,
        "mp4_path": str(output_mp4),
        "context": context,
    }
