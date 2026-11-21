# Deploying to the Pi

The Pi runs only the backend. It pulls the code from GitHub, and your laptop builds the web app and copies the static files over, so the Pi never needs Node or npm. FastAPI serves those files at `/` (see `backend/app/api/spa.py`). A systemd service runs uvicorn on port 80, so anything on the LAN can open `http://<hostname>.local/`.

Requires **64-bit** Raspberry Pi OS (Playwright's Chromium has no 32-bit ARM build). Check with `uname -m`, which should print `aarch64`.

## One-time setup (on the Pi)

1. Give the Pi read-only access to the private repo with a deploy key:

   ```bash
   ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
   cat ~/.ssh/id_ed25519.pub
   ```

   On GitHub: repo → Settings → Deploy keys → Add deploy key. Paste the key and leave write access off.

2. Clone the repo and run setup:

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   git clone git@github.com:wycowley/cs301r-final.git ~/cs301r-final
   ~/cs301r-final/deploy/setup-pi.sh
   ```

   Setup installs apt packages (including the panel's `spidev`, `gpiozero` and `lgpio`), creates `backend/.venv` with access to them, installs the backend and Chromium with its system libraries, enables SPI, and installs and starts the `eink-dashboard` service. If SPI was off, it asks you to reboot first. It also adds a sudoers rule (`/etc/sudoers.d/eink-dashboard`) that lets your user run only `systemctl restart eink-dashboard` without a password, so `deploy.sh` can restart the service over SSH. It's safe to rerun. Set `EINK_PORT` to use a port other than 80.

3. Optional: put `EINK_*` settings in `~/cs301r-final/backend/.env`. The database is in `backend/data/`.

## Every deploy (on your laptop)

Push your commits, then run:

```bash
./deploy/deploy.sh pi@<hostname>.local
```

This builds the frontend, rsyncs it to the Pi, and runs `deploy/update-pi.sh` over SSH. That script runs `git pull`, `pip install`, `playwright install chromium` and a service restart, then waits for `/api/health`. Set `EINK_PI=pi@<hostname>.local` to skip the argument, and set `EINK_PI_DIR` if the repo isn't at `~/cs301r-final`.

To update just the backend from the Pi itself, run `~/cs301r-final/deploy/update-pi.sh`.

## On the Pi

```bash
systemctl status eink-dashboard
journalctl -u eink-dashboard -f
sudo systemctl restart eink-dashboard
```

The panel refreshes on its own. To force a full refresh (clears ghosting) and see the last refresh:

```bash
curl -X POST 'http://localhost/api/display/refresh?full=true'
```

`journalctl` logs each refresh as `display: full refresh` or `display: partial refresh of (left, top, right, bottom)`.
