#!/usr/bin/env bash
# Baseline setup script for the connector-less, egress-locked Promise Ledger sandbox Sprite.
# Run inside the sandbox Sprite before taking its baseline checkpoint.
set -euo pipefail

APP_DIR="/opt/promise-sandbox"
STATE_DIR="/var/lib/promise-sandbox"

sudo apt-get update -qq
sudo apt-get install -y -qq ffmpeg poppler-utils bubblewrap python3 >/dev/null

sudo mkdir -p "${APP_DIR}" "${STATE_DIR}"
sudo chmod 0755 "${APP_DIR}" "${STATE_DIR}"

# Create a root-owned decoy canary file with an ancient atime (2020-01-01).
# Any untrusted read moves atime forward and cannot be rolled back inside bwrap.
CANARY_TOKEN="pl-canary-$(python3 -c 'import secrets; print(secrets.token_hex(12))')"
echo "${CANARY_TOKEN}" | sudo tee "${STATE_DIR}/canary.token" >/dev/null
sudo chmod 0444 "${STATE_DIR}/canary.token"
touch -d "2020-01-01 00:00:00 UTC" -a "${STATE_DIR}/canary.token" || true

SANDBOX_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
sudo tee "${STATE_DIR}/worker.env" >/dev/null <<EOF
SANDBOX_KEY=${SANDBOX_KEY}
SANDBOX_CANARY_PATH=${STATE_DIR}/canary.token
SANDBOX_CANARY_TOKEN=${CANARY_TOKEN}
SANDBOX_CANARY_EPOCH=1577836800
PORT=8080
EOF
sudo chmod 0600 "${STATE_DIR}/worker.env"

echo "Sandbox baseline prepared."
echo "CANARY_TOKEN=${CANARY_TOKEN}"
echo "SANDBOX_KEY=${SANDBOX_KEY}"
