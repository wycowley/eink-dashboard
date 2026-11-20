#!/usr/bin/env bash
# One-time Pi setup; safe to rerun. Run on the Pi from the repo: ./deploy/setup-pi.sh
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${EINK_PORT:-80}"
SERVICE=eink-dashboard

if [ "$(uname -m)" != "aarch64" ]; then
  echo "Warning: $(uname -m) isn't 64-bit ARM. Playwright's Chromium needs 64-bit Raspberry Pi OS." >&2
fi

sudo apt-get update
sudo apt-get install -y git rsync python3-venv python3-pip

[ -d "$REPO/backend/.venv" ] || python3 -m venv "$REPO/backend/.venv"
"$REPO/backend/.venv/bin/pip" install --upgrade pip
"$REPO/backend/.venv/bin/pip" install -e "$REPO/backend"
sudo "$REPO/backend/.venv/bin/playwright" install-deps chromium

sudo tee "/etc/systemd/system/$SERVICE.service" >/dev/null <<EOF
[Unit]
Description=E-ink dashboard
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$REPO/backend
ExecStart=$REPO/backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE"
"$REPO/deploy/update-pi.sh"
