#!/usr/bin/env bash
set -euo pipefail

echo "[setup] Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

echo "[setup] Installing Playwright chromium..."
python -m playwright install chromium
python -m playwright install-deps chromium 2>/dev/null || true

echo "[setup] Creating runtime dirs..."
mkdir -p tmp/scrape tmp/rendered tmp/artifacts

echo "[setup] Done."
