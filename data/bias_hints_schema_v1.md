# bias_hints.json — Athena's bias layer for Pinterest content-gen

**Path:** `/root/repos/pinterest-pipeline-routine/data/bias_hints.json`
**Schema version:** 1.0
**Owner:** written by `compass-consumer` agent, read by `daily_content_gen.py` + `lib/motion_render.py`
**Stale threshold:** content-gen IGNORES this file if `updated_at` is >30 days old (assume Athena dark).

## Purpose

Athena observes which templates / categories / voice tones perform best in lens-out analytics. When she issues a `BIAS` recommendation, compass-consumer translates it into weights here. Pipeline reads on every content-gen run and biases random selection.

This is the **autonomous feedback loop** — Athena learns from analytics, biases drift into pipeline, pipeline output changes, lens picks up new pattern, Athena adjusts.

## Schema

```json
{
  "schema_version": "1.0",
  "updated_at": "2026-05-18T07:30:00Z",
  "source_recommendation": "vault/projects/sosmed_analytics_viral_engine/mailbus/athena-recommendations/2026-05-18_NNNN_bias-template-mix.md",

  "template_weights": {
    "m1-kraft-editorial": 1.0,
    "m4-glass-dark": 1.2,
    "m5-magazine": 0.5,
    "m6-kraft-botanical": 1.0,
    "m8-risograph": 1.5
  },

  "category_weights": {
    "kitchen": 1.0
  },

  "notes": "Free-text trail of why current weights are what they are. Each compass-consumer write should append a one-liner with date + rec source."
}
```

## Field semantics

### `template_weights` (object: template_id → float)

Used by `motion_render.py` `apply_bias_hints()` to weight `random.choice` on the template pool (after cooldown filter). Higher weight = more likely to be picked. Default: 1.0 (uniform). Templates not listed get implicit 1.0.

**Valid range:** 0.1 to 3.0. Outside this range = suspect, compass-consumer should escalate instead of writing.

**Compass-consumer cap:** if Athena recommends a weight outside [0.1, 3.0], clamp to bounds + add note explaining the clamp.

### `category_weights` (object: category → float)

Used by `daily_content_gen.py` `pick_category()`. Same semantics as template_weights. Categories currently in use: `kitchen` (V1.0 lock).

### `updated_at` (ISO-8601 UTC timestamp)

Pipeline checks this. If `updated_at` is >30 days old, `bias_hints.json` is IGNORED — fall back to uniform random.

Rationale: prevents a stale BIAS recommendation from continuing to skew the pipeline if Compass goes dark. Stale-skew is worse than no-bias.

### `source_recommendation` (string)

Relative path to the Athena rec that produced this bias. Audit trail — if pipeline behavior surprises Harto, he can trace back to the rec.

### `notes` (string)

Append-only commentary. Each compass-consumer write should add a one-line note (date + rec basename + summary). Helps debugging.

## Initial state

When the file doesn't exist, pipeline behaves as if all weights are 1.0 (uniform). Compass-consumer creates the file on first `ACT` decision.

## Update protocol (compass-consumer)

1. Read current `bias_hints.json` (if exists), else start with `{template_weights: {}, category_weights: {}, notes: ""}`.
2. Apply the rec's bias deltas (additive merge on `template_weights` + `category_weights`).
3. Clamp each weight to [0.1, 3.0].
4. Set `updated_at` to current UTC ISO-8601.
5. Set `source_recommendation` to rec relative path.
6. Append a note: `f"{date} — applied {rec_basename}: <summary>"`.
7. Write back.

## Stale-fallback in pipeline

`motion_render.py` and `daily_content_gen.py` each load `bias_hints.json`. On any of:
- File doesn't exist
- File doesn't parse as JSON
- `updated_at` is >30d old
- `schema_version` is missing or unrecognized

→ silently fall back to uniform weights (`{}`) + log a warning at INFO level. **Never crash on bias_hints issues.** A bad bias file should never block content-gen.

## Why not just bypass cooldown?

The template cooldown filter (A3, 2026-05-18) is a SAFETY net: no template can be used >2x in 7d. This prevents repeat-headline bleeding even if bias_hints accidentally favors one template strongly.

Bias hints layer on TOP of cooldown — when multiple templates pass cooldown, weighted-random picks among them. So a template_weight of 3.0 just means "preferred when eligible," not "ignore cooldown."

## End-to-end loop

```
Athena analyzes lens-out (daily)
  → writes athena-recommendations/<date>_<topic>.md
  → compass-consumer cron (every 6h) reads unconsumed recs
  → for BIAS recs: updates bias_hints.json
  → pipeline content-gen (daily 22:00 WIB) reads bias_hints
  → biased template selection produces N pins
  → pins land in pending/, Harto approves
  → pins post live
  → next lens scrape picks up metrics on new pins
  → Athena's next analysis sees impact of bias
  → adjusts or doubles down
```
