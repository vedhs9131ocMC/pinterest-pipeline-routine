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
python scripts/daily_content_gen.py >> "$LOG_DIR/content-gen.log" 2>&1
EXIT=$?
echo "[$(date -u +%FT%TZ)] content-gen exit=$EXIT" >> "$LOG_DIR/content-gen-heartbeat.log"
exit $EXIT
