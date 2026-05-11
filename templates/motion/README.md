# Motion Pin Templates (v2, parameterized for pipeline)

Each subfolder is a self-contained HyperFrames composition.
Orchestrator (`scripts/post_motion_pin.py`, build NEXT session) will:
1. random.choice(list of 7 templates)
2. Copy template folder to /tmp/render-{slug}/
3. Substitute Jinja2 vars in `index.html` with queue item data
4. Copy product photo to `/tmp/render-{slug}/assets/product.jpg`
5. `npx hyperframes render` → MP4
6. Upload to Pinterest via PinterestVideoPoster (channel="chrome")

## Required template variables (Jinja2)

| Variable | Type | Example | Used by |
|---|---|---|---|
| `image_path` | str | `assets/product.jpg` | ALL |
| `price_dollars` | str | `13` | ALL |
| `price_cents` | str | `99` | ALL |
| `strike_price` | str | `24.99` | M1, M4, M6, M8, M9 |
| `savings_pct` | str | `44` | M9 |
| `rating` | str | `4.6` | ALL |
| `review_count_short` | str | `173k` | M4, M6, M8, M10 |
| `review_count_long` | str | `173,000` | M1, M5, M8, M9 |
| `features` | list[str] | `["5 KG / 11 LB", "5 UNITS", "BACKLIT LCD", "304 STAINLESS"]` | M1, M4, M6, M8 |
| `size_label` | str | `5KG` | M9, M10 |
| `product_short_name` | str | `Etekcity 5kg` | M5 |
| `product_subline` | str | `304 stainless · backlit` | M5 |

## Brand-voice copy hardcoded per template

Each template has its own brand voice (e.g. M1 says "we kept coming back to", M5 says "obsession").
These are NOT parameterized — they're the variant's design identity.

Variations across products come from:
- Different product photo (`image_path`)
- Different price, rating, features
- Different `size_label` and `product_short_name`

## Templates inventory

- `m1-kraft-editorial/` — Warm kraft + serif headline + glass chip + wax seal
- `m4-glass-dark/` — Dark navy + halo glow + glass cards + gold gradient price
- `m5-magazine/` — Cream paper + Playfair Display + magazine masthead + pull-quote
- `m6-kraft-botanical/` — Kraft + hand-drawn botanicals + field card + wax seal stamp-down
- `m8-risograph/` — Riso 2-color + halftone + chunky stencil + speech bubble price
- `m9-shopee/` — Marketplace red/yellow + flash sale banner + countdown + huge CTA
- `m10-anime-cute/` — Pastel pink + sparkles + kawaii mascot + heart price

## Source

PoC session 2026-05-11. Originals in `C:/Users/harto/demos/pin-demo/m{N}-v2-{name}.html`.
