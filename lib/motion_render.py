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

# Full template pool (random pick).
# 2026-05-12: m1/m4/m8/m9 now wrap strike_price + savings_pct in {% if %} Jinja
# conditionals so strike-element renders invisibly when scraper hasn't extracted
# real list_price. m5/m6/m10 never had strike. → All 7 safe to use.
ALL_TEMPLATES = [
    "m1-kraft-editorial",
    "m4-glass-dark",
    "m5-magazine",
    "m6-kraft-botanical",
    "m8-risograph",
    # m9-shopee + m10-anime-cute disabled 2026-05-12 — both consistently hang
    # at hyperframes render (>480s timeout). Re-add if root cause fixed.
    # "m9-shopee",
    # "m10-anime-cute",
]
# Kept for backward compat with callers that import it.
STRIKE_SAFE_TEMPLATES = ALL_TEMPLATES


class MotionRenderError(Exception):
    pass



class NoTemplateForCategoryError(MotionRenderError):
    """Raised when no template has the product category in its allowed_categories list.
    Caller should write the pin to data/rejected/ with reason=category_mismatch."""
    pass


_TEMPLATE_META_CACHE: dict[str, dict] = {}


def _load_template_meta(name: str) -> dict:
    """Load and cache meta.json for a template."""
    if name in _TEMPLATE_META_CACHE:
        return _TEMPLATE_META_CACHE[name]
    import json
    meta_path = TEMPLATES_DIR / name / "meta.json"
    if not meta_path.exists():
        meta = {}
    else:
        try:
            meta = json.loads(meta_path.read_text())
        except Exception as e:
            logger.warning(f"meta.json parse failed for {name}: {e}")
            meta = {}
    _TEMPLATE_META_CACHE[name] = meta
    return meta


def templates_for_category(category: str, pool: list[str] | None = None) -> list[str]:
    """Filter template pool to those whose meta.json declares category in allowed_categories.

    If a template's meta.json lacks `allowed_categories` field, treat as PERMISSIVE
    (allows all categories) - preserves backward compat for templates not yet annotated.
    A template explicitly declaring `allowed_categories: []` is treated as ZERO categories.

    Raises NoTemplateForCategoryError if no template in pool allows this category.
    """
    base = pool or ALL_TEMPLATES
    allowed = []
    for name in base:
        meta = _load_template_meta(name)
        cats = meta.get("allowed_categories")
        if cats is None:
            allowed.append(name)
        elif category in cats:
            allowed.append(name)
    if not allowed:
        raise NoTemplateForCategoryError(
            f"no template in pool={base} allows category={category!r}. "
            f"Either add category to a template's meta.json allowed_categories, "
            f"or skip this product (write to data/rejected/ with reason=category_mismatch)."
        )
    return allowed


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

    # strike_price + savings_pct: intentionally EMPTY — templates wrap these in
    # {% if strike_price %}...{% endif %} so visual strike element hides cleanly
    # without fabricating a misleading discount. See feedback_strike_price_safety_rule.md.
    strike_price = ""
    savings_pct = ""

    return {
        "image_path": "assets/product.jpg",
        "title": title,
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


def _recent_template_uses(days: int = 7) -> dict[str, int]:
    """Count how often each motion_template appears in data/posted/*.json over last N days.

    Reads posted_at field for time filter; missing posted_at counts the file regardless
    (conservative - assumes recent).
    """
    import json, time
    posted_dir = ROOT / "data" / "posted"
    if not posted_dir.exists():
        return {}
    cutoff = time.time() - days * 86400
    counts: dict[str, int] = {}
    for p in posted_dir.glob("*.json"):
        try:
            rec = json.loads(p.read_text())
        except Exception:
            continue
        posted_at = rec.get("posted_at", 0)
        if posted_at and posted_at < cutoff:
            continue
        tmpl = rec.get("motion_template")
        if not tmpl:
            continue
        counts[tmpl] = counts.get(tmpl, 0) + 1
    return counts


def apply_cooldown_filter(pool: list[str], max_uses: int = 2, days: int = 7) -> list[str]:
    """Filter pool to templates used fewer than max_uses times in last N days.

    Returns filtered pool. If all templates exceed cooldown (rare on small pools),
    returns the least-used template as fallback so something still ships.
    """
    if not pool:
        return pool
    counts = _recent_template_uses(days=days)
    eligible = [t for t in pool if counts.get(t, 0) < max_uses]
    if eligible:
        return eligible
    # All templates exhausted - return least-used (graceful degradation)
    pool_with_counts = sorted(pool, key=lambda t: counts.get(t, 0))
    logger.warning(
        f"all templates in pool={pool} exceeded cooldown ({max_uses} uses in {days}d); "
        f"falling back to least-used: {pool_with_counts[0]} ({counts.get(pool_with_counts[0], 0)} uses)"
    )
    return [pool_with_counts[0]]



def _load_bias_hints() -> dict:
    """Read /root/repos/pinterest-pipeline-routine/data/bias_hints.json if present + fresh.

    Returns empty dict if file missing, malformed, or updated_at >30d old. Pipeline must
    NEVER crash on bias_hints issues — silent fallback to uniform is the rule.
    """
    import json, time
    from datetime import datetime, timezone
    bias_path = ROOT / "data" / "bias_hints.json"
    if not bias_path.exists():
        return {}
    try:
        data = json.loads(bias_path.read_text())
    except Exception as e:
        logger.warning(f"bias_hints.json parse failed: {e} - using uniform weights")
        return {}
    if data.get("schema_version") != "1.0":
        logger.warning(f"bias_hints.json schema_version unrecognized: {data.get('schema_version')!r} - using uniform")
        return {}
    updated_at = data.get("updated_at")
    if updated_at:
        try:
            updated_dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - updated_dt).total_seconds() / 86400
            if age_days > 30:
                logger.warning(f"bias_hints.json stale ({age_days:.1f}d old) - using uniform weights")
                return {}
        except Exception as e:
            logger.warning(f"bias_hints.json updated_at parse failed: {e} - using uniform")
            return {}
    return data


def weighted_choice(pool: list[str]) -> str:
    """random.choice(pool), but biased by bias_hints.json template_weights when present.

    Weights default to 1.0 for any template not explicitly listed. Returns string template id.
    Never raises - falls back to uniform on any anomaly.
    """
    if not pool:
        raise MotionRenderError("weighted_choice: empty pool")
    bias = _load_bias_hints()
    weights_map = bias.get("template_weights") or {}
    if not weights_map:
        return random.choice(pool)
    weights = [float(weights_map.get(t, 1.0)) for t in pool]
    # Clamp defensively (in case bias_hints has out-of-range values)
    weights = [max(0.1, min(3.0, w)) for w in weights]
    if all(w == weights[0] for w in weights):
        return random.choice(pool)  # uniform = fast path
    chosen = random.choices(pool, weights=weights, k=1)[0]
    logger.info(f"weighted_choice: pool={pool} weights={weights} -> {chosen}")
    return chosen



def render_motion_pin(
    *,
    product: dict[str, Any],
    slug: str,
    source_image: Path,
    output_mp4: Path,
    template_choice: str | None = None,
    template_pool: list[str] | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    """
    Render a motion pin video for `slug`. Returns dict with chosen template + mp4 path + context.

    `source_image` will be copied to scratch as assets/product.jpg.
    `output_mp4` is the permanent destination — directory will be created if needed.
    """
    pool = template_pool or ALL_TEMPLATES
    if category and not template_choice:
        # 2026-05-18 [flint]: filter pool by allowed_categories from each template meta.json.
        # Prevents Ring Doorbell + Kitchen Finds bug class. If no template allows this product
        # category, raises NoTemplateForCategoryError for caller to write to data/rejected/.
        pool = templates_for_category(category, pool=pool)
    if not template_choice:
        # 2026-05-18 [flint]: cooldown filter - each template max 2x in last 7d. Forces
        # rotation across the 5-template pool so the "identical headline across 3 products"
        # bug class (caused by hardcoded headlines inside m5-magazine) can't manifest.
        # Real fix is per-product copy_gen.py; this prevents the bug until that lands.
        pool = apply_cooldown_filter(pool, max_uses=2, days=7)
    # 2026-05-18 [flint]: weighted_choice respects bias_hints.json (written by compass-consumer
    # from Athena recommendations). Falls back to uniform random when bias file missing/stale.
    chosen = template_choice or weighted_choice(pool)
    template_dir = TEMPLATES_DIR / chosen
    if not template_dir.exists():
        raise MotionRenderError(f"template not found: {template_dir}")

    scratch = Path(f"/tmp/motion-render-{slug}-{int(time.time())}")
    if scratch.exists():
        shutil.rmtree(scratch)
    shutil.copytree(template_dir, scratch)

    # copy product photo. Defensive auto-resize: hyperframes' bundled chrome-headless-shell
    # has been observed to hang on large progressive JPEGs (homaxy 2026-05-12: 1401×1255
    # progressive caused repeat render timeouts; downsizing to 800px + baseline fixed it).
    # Cap source photo at 800px largest side, baseline JPEG, quality 82.
    assets_dir = scratch / "assets"
    assets_dir.mkdir(exist_ok=True)
    photo_dest = assets_dir / "product.jpg"
    try:
        from PIL import Image
        img = Image.open(source_image).convert("RGB")
        img.thumbnail((800, 800), Image.LANCZOS)
        img.save(photo_dest, "JPEG", quality=82, progressive=False, optimize=True)
        logger.info(f"motion[{chosen}]: scratch={scratch} photo resized to {img.size}")
    except Exception as e:
        # Fallback to raw copy if PIL unavailable / unsupported format
        logger.warning(f"motion[{chosen}]: image resize failed ({e}); copying raw")
        shutil.copy2(source_image, photo_dest)
        logger.info(f"motion[{chosen}]: scratch={scratch} photo={photo_dest.name}")

    # substitute Jinja in index.html. Use copy_gen for ALL visible-text vars
    # (masthead/headline/pull-quote/cta/etc.) — templates are pure structure now.
    # build_motion_context() is kept as a deprecated shim; copy_gen.generate_copy()
    # is the authoritative source.
    from lib.copy_gen import generate_copy
    board = product.get("board", "")
    context = generate_copy(product, chosen, board)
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
