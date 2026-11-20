#!/usr/bin/env bash
# Run on your laptop: builds the web app, copies it to the Pi, then pulls and restarts there.
# Usage: ./deploy/deploy.sh [user@host]   (or set EINK_PI; EINK_PI_DIR is the repo path on the Pi)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PI="${1:-${EINK_PI:-}}"
PI_DIR="${EINK_PI_DIR:-cs301r-final}"
[ -n "$PI" ] || { echo "Usage: $0 user@host (or set EINK_PI)" >&2; exit 1; }

# The Pi pulls from GitHub, so it only gets what's pushed.
git -C "$REPO" fetch -q
if [ -n "$(git -C "$REPO" status --porcelain)" ]; then
  echo "Warning: uncommitted changes won't reach the Pi's backend (the frontend build includes them)." >&2
fi
if [ "$(git -C "$REPO" rev-parse HEAD)" != "$(git -C "$REPO" rev-parse '@{u}')" ]; then
  echo "Warning: HEAD isn't the same as its upstream; push first so the Pi gets the same backend." >&2
fi

cd "$REPO/frontend"
[ -d node_modules ] || npm ci
npm run build

ssh "$PI" "mkdir -p $PI_DIR/frontend/dist/frontend/browser"
rsync -az --delete "$REPO/frontend/dist/frontend/browser/" "$PI:$PI_DIR/frontend/dist/frontend/browser/"
ssh "$PI" "$PI_DIR/deploy/update-pi.sh"
