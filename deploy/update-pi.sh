#!/usr/bin/env bash
# Pulls, installs backend deps and restarts the service. Run on the Pi (deploy.sh does this over SSH).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$REPO/backend/.venv"

git -C "$REPO" pull --ff-only
"$VENV/bin/pip" install -q -e "$REPO/backend"
"$VENV/bin/playwright" install chromium
sudo systemctl restart eink-dashboard

for _ in $(seq 1 30); do
  if curl -fsS "http://localhost:${EINK_PORT:-80}/api/health" >/dev/null 2>&1; then
    echo "Running at http://$(hostname).local/"
    exit 0
  fi
  sleep 1
done
echo "Service didn't come up; see: journalctl -u eink-dashboard -n 50" >&2
exit 1
