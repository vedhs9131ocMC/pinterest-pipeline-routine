#!/bin/bash
# Pinterest pipeline daily content generation wrapper — fires nightly at 22:00 WIB.
# Sources NVM Node 22 (required by hyperframes@0.5.3 motion render).
set -u
export NVM_DIR="$HOME/.nvm"
# shellcheck disable=SC1091
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
export PATH="$HOME/.nvm/versions/node/v22.22.2/bin:$PATH"

cd /root/repos/pinterest-pipeline-routine || exit 1
source venv/bin/activate
LOG_DIR=/var/log/pinterest-pipeline
mkdir -p "$LOG_DIR"

# Patch 2026-05-17: pre-kill any stale content_gen procs from a prior hung run
# (history: 2026-05-13..05-16 every run exited 143 = SIGTERM from cron overlap).
STALE_PIDS=$(pgrep -f "daily_content_gen.py" || true)
if [ -n "$STALE_PIDS" ]; then
  echo "[$(date -u +%FT%TZ)] killing stale daily_content_gen pids: $STALE_PIDS" \
    | tee -a "$LOG_DIR/content-gen.log" "$LOG_DIR/content-gen-heartbeat.log"
  kill -9 $STALE_PIDS 2>/dev/null || true
  sleep 2
fi

# Patch 2026-05-18 [flint]: also kill orphan chrome-headless-shell processes from prior failures.
# When daily_content_gen.py is SIGTERM'd by timeout (exit=143), the chrome-headless-shell
# subprocesses it spawned can survive as zombies, accumulating CPU + GPU pressure.
# Observed 2026-05-18: 26 zombies / load avg 11.41 on 2-core VPS, causing fresh renders
# to slow past the 480s motion_render timeout. Real root cause of "rendered=0" epidemic.
STALE_CHROME=$(pgrep -f "chrome-headless-shell" || true)
if [ -n "$STALE_CHROME" ]; then
  CHROME_COUNT=$(echo "$STALE_CHROME" | wc -w)
  echo "[$(date -u +%FT%TZ)] killing $CHROME_COUNT orphan chrome-headless-shell pids: $STALE_CHROME" \
    | tee -a "$LOG_DIR/content-gen.log"
  kill -9 $STALE_CHROME 2>/dev/null || true
  sleep 2
fi

# Pre-render guard (added 2026-05-15): assert templates have NO hardcoded literals
# before producing any motion pin. See feedback_audit_template_hardcoded_before_widening_pool.md
# for the rule and the 2026-05-13 + 2026-05-15 regression history.
if ! python tests/test_no_template_literals.py >> "$LOG_DIR/content-gen.log" 2>&1; then
  echo "[$(date -u +%FT%TZ)] FAIL pre-render lint — templates have hardcoded literals; aborting content-gen" \
    | tee -a "$LOG_DIR/content-gen.log" "$LOG_DIR/content-gen-heartbeat.log"
  exit 1
fi

# Patch 2026-05-17: hard 90-min wall-clock cap so a hung Playwright/HyperFrames render
# cannot pile up across the next 24h cron fire.
timeout --signal=TERM --kill-after=30s 5400 \
  python scripts/daily_content_gen.py >> "$LOG_DIR/content-gen.log" 2>&1
EXIT=$?
echo "[$(date -u +%FT%TZ)] content-gen exit=$EXIT" >> "$LOG_DIR/content-gen-heartbeat.log"
exit $EXIT
