#!/bin/bash
# Pinterest pipeline cron wrapper — fires from /etc/crontab at 09:30/13:30/21:30 WIB
# Sources NVM Node 22 (required by hyperframes@0.5.3 — uses util.styleText, Node 22+).
set -u
export NVM_DIR="$HOME/.nvm"
# shellcheck disable=SC1091
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
export PATH="$HOME/.nvm/versions/node/v22.22.2/bin:$PATH"

cd /root/repos/pinterest-pipeline-routine || exit 1
source venv/bin/activate
LOG_DIR=/var/log/pinterest-pipeline
mkdir -p "$LOG_DIR"
TS=$(date -u +%Y-%m-%dT%H-%M-%SZ)
python scripts/run_batch.py --count 1 >> "$LOG_DIR/run_${TS}.log" 2>&1
EXIT=$?
echo "[$(date -u +%FT%TZ)] exit=$EXIT" >> "$LOG_DIR/heartbeat.log"
exit $EXIT
