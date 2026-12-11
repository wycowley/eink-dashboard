# Setting up your own

Everything you need to run the dashboard yourself, from parts to first prompt. The deeper references are [HARDWARE.md](HARDWARE.md), [DEPLOY.md](DEPLOY.md) and [AUTHENTICATION.md](AUTHENTICATION.md).

## Before you start

- **There's no login.** Anyone on your local network can open the web app and use the agent, along with everything you've connected it to: your Gmail, calendar, MCP servers and paid API keys. Run it only on a network where you trust everyone.
- **Secrets are stored in plain text** in the SQLite database (`backend/data/dashboard.db`). The API has no route that returns them, but anyone who can read that file, or the Pi's SD card, can read your keys and tokens.
- **Not every MCP server will connect.** It depends on the sign-in the server supports. Servers that don't allow automatic client registration, or only accept `localhost` redirect URLs, won't work through the relay. Use the service's API key instead if it has one. See [AUTHENTICATION.md](AUTHENTICATION.md#remote-mcp-servers).
- **You'll likely need a Pi with 2GB of RAM**, mostly because screens are HTML rendered by a headless Chromium. A smaller Pi would need a different way for the agent to build screens and for the backend to render them, such as drawing straight to an image with Pillow.

## What you need

**Hardware**

| Part                                                          | Notes                                                                                                                          |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Raspberry Pi with 2GB+ RAM                                    | Must run **64-bit** Raspberry Pi OS (`uname -m` prints `aarch64`). Playwright's Chromium has no 32-bit ARM build.              |
| microSD card (16GB+) and power supply                         |                                                                                                                                |
| Waveshare 7.5" e-Paper HAT, **V2** (800x480, black and white) | Plugs onto the 40-pin header and talks over SPI. Pins: [HARDWARE.md](HARDWARE.md#e-ink-panel). Other panels need a new driver. |
| KY-040 rotary encoder (optional)                              | Switches screens. Wiring: [HARDWARE.md](HARDWARE.md#knob). Set `EINK_KNOB=none` if you skip it.                                |

The panel is optional for trying things out: the web app always shows a preview of the screen, and with `EINK_DISPLAY_DRIVER=mock` each frame the panel would get is written to `backend/data/display.png`.

**Accounts**

| Account                    | Needed for                                        | Required?                                                |
| -------------------------- | ------------------------------------------------- | -------------------------------------------------------- |
| OpenAI API key             | The agent and the `llm_transform` tool            | Yes                                                      |
| GitHub                     | The Pi pulls the code from your fork              | Yes, for the Pi                                          |
| Firebase (free Spark plan) | Hosting your own OAuth relay                      | Only for Google sign-in or MCP servers that need sign-in |
| Google Cloud project       | An OAuth app for Gmail, Calendar, Tasks and Drive | Only for Google integrations                             |

Keys for other services (OpenWeatherMap, Todoist, …) are entered later in the web app, when the agent asks for them.

**On your laptop:** Python 3.11+, Node `^22.22.3 || ^24.15.0 || >=26`, and SSH access to the Pi.

## 1. Try it locally first

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/playwright install chromium
.venv/bin/uvicorn app.main:app --reload
```

```bash
cd frontend
npm install
npm start
```

Open http://localhost:5173. Then [add your OpenAI key](#3-add-your-openai-key) and send the agent a message.

## 2. The `.env` file

Settings live in `backend/app/config.py`. Each one can be overridden by an `EINK_<NAME>` environment variable or a line in `backend/.env` (read from the backend's working directory). Only `EINK_`-prefixed lines are read. The file is gitignored: it never goes into the repo, so create it by hand on each machine.

API keys for services do **not** go here. They go in the web app, which stores them in SQLite as secrets.

```bash
# backend/.env

# Google OAuth app (section 5). One line of JSON.
EINK_OAUTH_CLIENTS='{"google": {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-..."}}'

# Your own relay (section 4). Defaults to the project's relay.
EINK_OAUTH_RELAY_URL=https://<your-firebase-project>.web.app/

# Optional
EINK_LLM_MODEL=gpt-6-luna            # any OpenAI Responses API model
EINK_DISPLAY_DRIVER=auto             # auto | epd7in5_v2 | mock | none
EINK_KNOB=auto                       # auto | gpio | none
EINK_DISPLAY_FULL_REFRESH_HOURS=1    # how often a full refresh clears ghosting
EINK_DATA_DIR=data                   # where dashboard.db lives
```

The full list, with defaults, is the `Settings` class in [config.py](../backend/app/config.py). Restart the backend after changing it.

## 3. Add your OpenAI key

The agent reads the OpenAI key from the secret `openai_api_key` on any connection. Until one exists, sending a message fails with "no openai API key yet". The web app has no button to create this first connection, so create it once with the API (or the request console at `/admin`):

```bash
BASE=http://localhost:8000   # or http://<hostname>.local on the Pi

ID=$(curl -s -X POST $BASE/api/connections -H 'Content-Type: application/json' \
  -d '{"type": "api_key", "provider": "openai", "display_name": "OpenAI"}' \
  | python3 -c 'import sys, json; print(json.load(sys.stdin)["id"])')

curl -s -X PUT $BASE/api/connections/$ID/secrets/openai_api_key \
  -H 'Content-Type: application/json' -d '{"value": "sk-..."}'
```

After that the key shows on the Connections panel, where you can replace it.

## 4. The OAuth relay

**Why it exists.** OAuth providers send the user back to a fixed, public `https://` address after sign-in. Your Pi is at `http://<hostname>.local` on your home network, which a provider won't accept and can't reach. The relay is a static page on Firebase Hosting that sits in between:

```
web app on the LAN → provider's sign-in page → relay page → back to the Pi's /oauth/callback
```

The relay only redirects the browser. It never sees tokens, and it never exchanges codes: the Pi does that itself, with PKCE. It only sends the browser to a local address (`*.local`, `10.*`, `172.16–31.*`, `192.168.*`, loopback), so it can't be used as an open redirect. Details: [AUTHENTICATION.md](AUTHENTICATION.md#oauth-relay).

**Do you need your own?** The default, `https://eink-4a12c.web.app/`, works for anyone, since it holds no secrets. Deploy your own if you don't want to depend on someone else's hosting, or once you register Google with it:

```bash
npm i -g firebase-tools
cd relay
firebase login
firebase use --add        # pick or create your Firebase project
npm test
npm run deploy
```

Then set `EINK_OAUTH_RELAY_URL=https://<your-project>.web.app/` in `backend/.env`, with the trailing slash. Use that exact URL as the redirect URI in section 5.

You don't need anything else for MCP servers (Notion, Linear, …): the Pi registers itself with each server using the relay URL.

## 5. Google sign-in (optional)

Gmail, Calendar, Tasks and Drive need your own Google OAuth app:

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project.
2. **APIs & Services → Library:** enable the Gmail, Google Calendar, Google Tasks and Google Drive APIs you plan to use.
3. **OAuth consent screen:** user type External, publishing status **Testing**. Add every Google account that will sign in as a **test user**.
4. **Credentials → Create credentials → OAuth client ID:** type **Web application**. Under Authorized redirect URIs, add your relay URL exactly (e.g. `https://<your-project>.web.app/`).
5. Put the client ID and secret in `EINK_OAUTH_CLIENTS` in `backend/.env` (section 2).

In Testing mode Google shows an "unverified app" warning, and refresh tokens may expire after about 7 days. When one does, the connection shows Reconnect, or ask the agent to sign in again.

## 6. Put it on the Pi

1. Flash **64-bit** Raspberry Pi OS (Lite is fine) with Raspberry Pi Imager. In its settings, set a hostname (e.g. `eink`), your Wi-Fi, and SSH.
2. With the Pi off, attach the e-ink HAT and, if you have one, the knob.
3. Fork this repo, and point `git clone` in [DEPLOY.md](DEPLOY.md) at your fork.
4. Follow [DEPLOY.md](DEPLOY.md): add a deploy key, clone, and run `deploy/setup-pi.sh`. It installs everything, enables SPI (reboot when it asks), and runs the backend as the `eink-dashboard` service on port 80.
5. Create `~/cs301r-final/backend/.env` on the Pi (section 2), then `sudo systemctl restart eink-dashboard`.
6. From your laptop, build and ship the web app:

    ```bash
    ./deploy/deploy.sh pi@eink.local
    ```

7. Open `http://eink.local/`, [add your OpenAI key](#3-add-your-openai-key) with `BASE=http://eink.local`, and ask the agent for something, like "show the weather and today's calendar".

## Troubleshooting

| Symptom                              | Check                                                                                                |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------- |
| "no openai API key yet"              | Section 3.                                                                                           |
| Blank panel                          | `journalctl -u eink-dashboard -f`. SPI on (`ls /dev/spidev*`)? HAT seated and V2?                    |
| Ghosting on the panel                | `curl -X POST 'http://localhost/api/display/refresh?full=true'` on the Pi.                           |
| Google says `redirect_uri_mismatch`  | The redirect URI in Google Cloud must equal `EINK_OAUTH_RELAY_URL` exactly, trailing slash included. |
| Relay page says the link was refused | Open the web app at a LAN address (`eink.local` or `192.168.x.x`), not a public one.                 |
| Google says "access blocked"         | Add the account as a test user (section 5, step 3).                                                  |
| `eink.local` doesn't resolve         | Use the Pi's IP address. Some networks and older Android phones don't support mDNS.                  |
