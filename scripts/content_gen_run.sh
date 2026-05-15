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

# Pre-render guard (added 2026-05-15): assert templates have NO hardcoded literals
# before producing any motion pin. See feedback_audit_template_hardcoded_before_widening_pool.md
# for the rule and the 2026-05-13 + 2026-05-15 regression history.
if ! python tests/test_no_template_literals.py >> "$LOG_DIR/content-gen.log" 2>&1; then
  echo "[$(date -u +%FT%TZ)] FAIL pre-render lint — templates have hardcoded literals; aborting content-gen"     | tee -a "$LOG_DIR/content-gen.log" "$LOG_DIR/content-gen-heartbeat.log"
  exit 1
fi

python scripts/daily_content_gen.py >> "$LOG_DIR/content-gen.log" 2>&1
EXIT=$?
echo "[$(date -u +%FT%TZ)] content-gen exit=$EXIT" >> "$LOG_DIR/content-gen-heartbeat.log"
exit $EXIT
