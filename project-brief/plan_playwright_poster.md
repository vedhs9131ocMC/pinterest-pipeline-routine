# Plan — Playwright Pinterest Poster (1-Pin PoC)

**Status:** draft, pending Harto approval
**Created:** 2026-04-25
**Goal:** Post 1 pin (Dash Mini Waffle Maker PoC) to pinterest.com/vedhs9131 via Playwright on VPS with storage_state session. Validate posting flow + account safety before scaling.

## Architecture decisions (locked)
- **Host:** VPS `43.156.155.67` via talon subagent
- **Auth:** `storage_state.json` from manual Harto login (reused ~60-90 days)
- **Mode:** headless + playwright-stealth (fallback: headed via Xvfb if detection)
- **Scale:** 1 pin only for this PoC. No batch until account confirmed safe.

## Success criteria
1. Pin visible at `pinterest.com/vedhs9131/_saved/` within 2 min of script exit code 0
2. No captcha / MFA / warning on account post-run
3. Pin link resolves to Amazon affiliate URL with `homediy086-20` tag
4. Playwright script exits 0 with `published_pin_url` logged

## Phases

### P1 — Harto local prep (~10 min)
1. Open pinterest.com/vedhs9131 — verify login active, profile healthy
2. Verify at least 1 board exists ("Kitchen Finds" preferred); create if missing
3. Review + approve pin caption (Flint drafts in P2.0)
4. Confirm affiliate URL: `https://www.amazon.com/dp/B01M9I779L/?tag=homediy086-20`

### P2 — Flint code (~45 min) [domain: code]
- **P2.0:** Draft pin caption (title + desc) → Harto approves
- **P2.1:** `scripts/export_session.py` — launch headed Chrome, Harto logs in manually, script saves `storage_state.json` to local path on terminal prompt
- **P2.2:** `lib/pinterest_browser_poster.py` — Playwright class:
  - `__init__(state_path, headless=True)`
  - `load_session()` → launch browser + context with storage_state
  - `verify_logged_in()` → navigate to home, assert user avatar visible
  - `create_pin(image_path, title, description, link, board_name)` → full post flow
  - `verify_published()` → return pin URL or raise
- **P2.3:** `scripts/test_post_single.py` — orchestrator test: PoC pin + hardcoded metadata → poster → log result

### P3 — Session export [domain: harto-exec] (~5 min)
1. Harto run locally: `python scripts/export_session.py`
2. Browser opens → Harto logs in manually → terminal prompt enter
3. `storage_state.json` saved locally

### P4 — VPS deploy via talon (~15 min) [domain: vps]
1. Talon check: Python 3.11+, Playwright, Chromium installed on VPS (install if missing)
2. Talon SCP: code + `storage_state.json` + PoC pin image → `/root/pinterest-pipeline-playwright/`
3. Talon run: `python scripts/test_post_single.py` (headless + stealth)
4. Talon capture: stdout + exit code + any screenshots on failure

### P5 — Verify [domain: review] (~5 min)
1. Harto checks pinterest.com/vedhs9131 manually — pin visible?
2. Harto checks account settings — any warnings / suspicious activity flags?
3. Flint updates `project_pinterest_pipeline_v2.md` with result
4. **STOP + review before any scaling.**

## Risks + mitigations
| Risk | Mitigation |
|------|-----------|
| Headless detection by Pinterest | playwright-stealth plugin; fallback headed+Xvfb on VPS |
| Selector drift (Pinterest DOM changes) | Multi-fallback selectors per action; screenshot on any assertion fail |
| Upload flow variant (file-input vs drag-drop) | Probe both; prefer file-input; fallback drag-drop |
| Board dropdown requires scrolling | Use `page.get_by_text(board_name).click()` with scroll-into-view |
| Session cookie invalid on VPS (different IP from export) | Accept one-time re-login challenge; if happens often, pin VPS IP for exports |
| Account flag / captcha on first post | Conservative rate (1 pin only); headless-stealth; immediate stop if detected |

## Non-goals (explicitly out of scope)
- Running the content pipeline (scrape → AI research → render batch) — separate project phase
- Scheduler / jitter logic — not needed for single-pin test
- Batch posting (11-19 pins) — only after PoC success
- Multiple boards rotation — single board for this test
- Metrics / scoring feedback loop — v3 future work

## Dependencies
- VPS access via talon (working)
- Pinterest account vedhs9131 with at least 1 board
- Playwright python package + chromium browser
- Local Chrome for initial session export

## Decisions still needed from Harto
1. Board choice: "Kitchen Finds" or "Home DIY Essentials"? (default: Kitchen Finds)
2. Headless from P4, or headed+Xvfb for first post to be extra safe? (default: headless+stealth)
3. Approve plan → Flint starts P2 code

## Sub-agent usage
- **talon** — P4 VPS ops (SSH, SCP, remote execute)
- No other subagents needed. Flint executes P2 code directly.

## Memory updates after completion
- `project_pinterest_pipeline_v2.md` — log PoC result
- New `feedback_*.md` if lessons learned worth reusing
- `resume_next_session.md` — next-session openers
