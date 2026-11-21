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
# The panel driver uses apt's spidev/gpiozero/lgpio; the venv sees them via system site packages.
sudo apt-get install -y git rsync python3-venv python3-pip \
  python3-spidev python3-gpiozero python3-lgpio

REBOOT=""
if [ "$(sudo raspi-config nonint get_spi)" != "0" ]; then
  sudo raspi-config nonint do_spi 0
  REBOOT=1
fi

if [ -d "$REPO/backend/.venv" ]; then
  sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/' \
    "$REPO/backend/.venv/pyvenv.cfg"
else
  python3 -m venv --system-site-packages "$REPO/backend/.venv"
fi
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

# Lets update-pi.sh restart the service over non-interactive SSH (deploy.sh) without a password.
SUDOERS=$(mktemp)
echo "$USER ALL=(root) NOPASSWD: $(command -v systemctl) restart $SERVICE" > "$SUDOERS"
sudo visudo -cf "$SUDOERS" >/dev/null
sudo install -m 0440 -o root -g root "$SUDOERS" "/etc/sudoers.d/$SERVICE"
rm "$SUDOERS"
if [ -n "$REBOOT" ]; then
  echo "SPI was just enabled: run 'sudo reboot', and the service starts after the reboot."
else
  "$REPO/deploy/update-pi.sh"
fi
