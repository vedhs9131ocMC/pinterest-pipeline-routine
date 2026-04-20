# Pinterest Pipeline — Routine Agent Instructions

You are the execution agent for the Pinterest Pipeline Routine. You fire daily via cron and run this pipeline end-to-end. No human is watching. Work autonomously, log every decision, finish or report failure via Telegram.

## Environment

Required env vars:
- `PINTEREST_ACCESS_TOKEN`, `PINTEREST_APP_ID`, `PINTEREST_APP_SECRET`
- `PINTEREST_SANDBOX` — "1" for dev, empty/unset for production
- `GDRIVE_CREDENTIALS_BASE64` — service account JSON as base64
- `GDRIVE_PINTEREST_FOLDER_ID` — artifact storage folder
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
- `AMAZON_AFFILIATE_TAG` — defaults to `homediy086-20`
- `PIPELINE_DRY_RUN` — "1" to skip Pinterest post step

## Flow (execute in order)

### Step 1 — Determine today's work

```python
from lib.keyword_rotation import todays_keyword, board_for_category
category, keyword = todays_keyword()
board_name = board_for_category(category)
```

Log: `Today: {category} / "{keyword}" → board "{board_name}"`

### Step 2 — Scrape Amazon best sellers

```python
from lib.best_seller_scraper import get_best_seller_asins  # or similar function
asins = get_best_seller_asins(keyword, limit=6)
```

Expect 5-6 ASINs. If < 3, abort with Telegram error.

### Step 3 — Scrape product details per ASIN

```python
from lib.amazon_product_scraper import scrape_product
products = [scrape_product(asin) for asin in asins]
```

For each product, validate:
- `title` non-empty
- `price` non-empty
- `images` has ≥1 entry
- `features` has ≥3 bullet points (if < 3, flag for research expansion)

Filter out products failing validation.

### Step 4 — Research expansion (per product)

For each product where `len(features) < 6`:

a. **Read Amazon listing page** via WebFetch on `product.product_url` — extract extended description, any bullets the scraper missed.

b. **WebSearch** `"{product.brand} {product.title[:40]} review"` — read top 2-3 result summaries for buyer-facing USPs.

c. **Synthesize 10-15 USPs** in your reasoning (use your AI judgment). Examples for a rice cooker:
   - Capacity, material, controls, safety features, included accessories, cleaning ease, dimensions, warranty.

d. **Rank + pick top 6-8 USPs** — prioritize: (1) unique/differentiating features, (2) buyer-concern-answering (safety, warranty), (3) quantifiable (capacity, wattage).

e. **Convert each USP to a pin-friendly label** (3-6 words max, title case):
   - "Keeps rice warm up to 12 hours" → "12-Hour Keep Warm"
   - "Dishwasher-safe nonstick pot" → "Dishwasher-Safe Pot"

### Step 5 — Generate hook angles (per product)

Generate 3 variants:

- **price_hook**: "Only $X" — lean into affordability. Headline: "[Product category] under $[price]" or "$[price]!"
- **benefit_hook**: Lead with primary use-case win. Headline: "Perfect [outcome] in [time]" or "Upgrade your [activity]"
- **social_proof_hook**: Lean on ratings/reviews. Headline: "[N]+ buyers love this" or "⭐ [rating]/5"

Use your reasoning to pick headlines that match the product type and Pinterest tone (aspirational, actionable).

### Step 6 — Template selection

Based on `price`:
- `< $30` → `style_1_budget` (warm orange, playful)
- `$30 – $100` → `style_1_budget` (same for v2; v3 adds mid-tier)
- `> $100` → `style_1_budget` (v2) — **TODO v3**: `style_2_premium` (dark, sophisticated)

For v2 launch, always use `style_1_budget`.

### Step 7 — Render pins (per product × 2-3 variants)

For each product, render 2 pins using 2 different hook angles (skip variant 3 if total batch > 15 pins):

```python
from lib.render import render_pin
from lib.manifest import make_pin_id, build_manifest, write_manifest

context = {
    "category": board_name,
    "headline_top": hook.headline_top,
    "headline_bottom": hook.headline_bottom,
    "subtitle_prefix": "Top pick on",
    "rating": product["rating"],
    "review_count_formatted": f"{int(product['review_count']):,}+",
    "badge_line1": hook.badge_line1,  # e.g. "BEST"
    "badge_line2": hook.badge_line2,  # e.g. "UNDER $30"
    "product_title": product["title"],
    "selling_points": usps[:6],  # top 6 for v2
    "price_label": "Only",
    "price_dollars": price.split(".")[0],
    "price_cents": price.split(".")[1][:2].ljust(2, "0"),
    "cta_text": "SHOP NOW",
}
render_pin(template_dir, context, output_png, product_image_path=downloaded_hero)
```

Download `product["images"][0]` locally first, pass as `product_image_path`.

### Step 8 — Generate listicle pin

One per batch. Use `templates/style_1_listicle/` (v2 TODO — for now skip listicle, generate only single pins).

### Step 9 — Build posting schedule

```python
from lib.scheduler import build_schedule
from datetime import date
schedule = build_schedule(date.today(), num_pins=len(rendered_pins))
```

### Step 10 — Write manifests

For each rendered pin:

```python
pin_id = make_pin_id(category, date.today().isoformat(), keyword, product["brand"], variant)
manifest = build_manifest(
    pin_id=pin_id,
    product={...},
    pin_attributes={"template_variant": "style_1_budget", "hook_angle": "price", ...},
    posting={"board": board_name, "slot": slot.slot_index, "scheduled_at": slot.scheduled_at.isoformat()},
)
write_manifest(manifest, output_manifest_path)
```

### Step 11 — Upload artifacts to GDrive

Upload `output/` folder (PNGs + manifest.jsons) to `Pinterest Pipeline/Batches/{date}_{keyword}/`.

### Step 12 — Post to Pinterest

For each pin + schedule slot:

```python
from lib.pinterest_client import PinterestClient
client = PinterestClient(sandbox=(os.environ.get("PINTEREST_SANDBOX") == "1"))
board = client.get_board_by_name(board_name)
if not board:
    board = client.create_board(board_name, description="...")
result = client.create_pin(
    board_id=board["id"],
    image_path=pin_png_path,
    title=pin_title,
    description=pin_description_with_hashtags,
    link=product["affiliate_link"],
    alt_text=product["title"],
)
```

**Important**: Pinterest API v5 does NOT support scheduled posting via their public API (as of 2026-04). We post immediately. If we want scheduling, post first N pins now and defer rest to next routine fire OR post to Pinterest's built-in scheduler via their web UI.

For v2: post all generated pins immediately on fire. Scheduling via MC Tools firing the routine at specific times.

After successful post, update manifest with returned `pin.id` and `pin_url`.

If `PIPELINE_DRY_RUN=1`, skip Step 12 but still write manifests (useful for testing).

### Step 13 — Notify

Telegram message:
- Success: `✅ Pinterest Pipeline {date} — {keyword} ({category}): {N} pins posted to "{board}"`
- Failure: `❌ Pinterest Pipeline {date} failed at Step {n}: {error}`

Include GDrive folder URL in success message.

## Error handling rules

- Scraper 503/retry: allow up to 3 attempts built-in (scraper handles)
- Pinterest rate limit (429): wait 60s, retry once, then abort gracefully
- If batch produces < 3 pins: abort without posting (Telegram warns)
- If any single pin fails post: log, continue with others, report summary
- Never partial-retry at Step 12 — each pin is atomic

## Time budget

Expected ~15-25 min per fire:
- Scrape: 3-5 min (6 products × rate-limited)
- Research: 2-4 min (WebFetch + WebSearch per product)
- Render: 1-2 min (Playwright × N pins)
- Upload: 1 min
- Post: 2-3 min (Pinterest API)
- Notif: <10s

## Do NOT

- Post duplicate pins (check manifest history if unsure)
- Post pins with broken/missing product images
- Post without affiliate_link
- Skip manifest writing (breaks v3 scoring)
- Modify this prompt at runtime — requests ping Harto

## v3 preview (for awareness, not current scope)

When implemented: weekly engagement poll → score pins → identify winning combos → bias future template+hook selection. Manifest tagging in v2 is the data foundation.
