# Pinterest Pipeline Routine

Autonomous daily pipeline: Amazon best sellers → AI-researched pins → Pinterest posts → affiliate revenue.

## Architecture

- **Execution:** Claude Code Routine (cloud, scheduled daily)
- **Scraper:** Direct HTTP to Amazon (ported from legacy VPS pipeline)
- **Research:** WebFetch + WebSearch for USP enrichment
- **Render:** HTML+Playwright (chromium screenshot)
- **Post:** Pinterest API v5
- **Storage:** Google Drive artifact folder
- **Notif:** Telegram bot

## Flow per batch

```
Scheduled fire (cron) →
  Keyword rotation picks today's category + keyword →
  Amazon scrape (5-6 best sellers) →
  Per product: AI research (expand USPs) →
  Per product: generate 2-3 pin variants →
  Render 1 collage listicle pin →
  Total: 11-19 pins →
  Distribute post schedule (5 pins/day over 2-3 days) →
  Auto-post to Pinterest with affiliate links →
  GDrive artifact + Telegram notif
```

## Keyword rotation

- **Monday:** kitchen category (rice cooker, blender, air fryer, ...)
- **Tuesday:** home DIY category (drill set, tool organizer, ...)
- **Wednesday:** kitchen
- **Thursday:** home DIY
- ... alternating

## Posting schedule

3 time slots per day with ±30min random jitter (anti-bot):
- **Slot 1:** 9:00–10:30 AM
- **Slot 2:** 12:30–2:00 PM
- **Slot 3:** 8:00–10:00 PM (extended to 11 PM on weekends)

## Deploy

See `ROUTINE_PROMPT.md` for Claude Code Routine agent instructions.

## Local dev

```bash
bash setup.sh
python scripts/pipeline.py --keyword "rice cooker" --category kitchen --dry-run
```
