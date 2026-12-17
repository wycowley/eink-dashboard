# Backend

Layout and rules for the FastAPI backend. For what the system does and why, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Layout

```
backend/
  app/
    main.py          # FastAPI app; lifespan starts the scheduler
    config.py        # settings (paths, refresh interval, LLM model, etc.)

    models/          # Pydantic schemas: Tool, Namespace, Automation, Widget, Screen, Placement, StateEntry, Connection
    db/              # SQLite connection, schema/migrations, one repo module per entity
    api/             # FastAPI routers, one per resource
    auth/            # OAuth (PKCE, relay callback, token refresh), MCP server connect/registration
    tools/           # Tool interface + registry, builtin Python tools, HTTP + MCP executors, sandbox
    runtime/         # scheduler loop, automation executor
    llm/             # LLM client, usage recording, judge
    services/        # shared logic behind routers and agent tools, change journal, undo
    agent/           # the agent loop, its tools and skills (see AGENTS.md)
    inputs/          # physical controls: the knob
    display/         # screen → HTML → panel PNG (built); change detection, e-ink driver (+ mock)
  tests/
```

## Responsibilities

- **`models/`** is the source of truth for every artifact's shape. They define what `db/` stores, what `api/` validates, and what agents must output.
- **`db/`** is the only code that talks to SQLite. Each repo module reads and writes one entity using `models/` types. Secrets are stored apart from tool definitions. Nested transactions raise; pass the open `conn` to helpers.
- **`api/`** holds thin routers, all under `/api`: namespaces, tools, automations, widgets, screens (placements nested under each screen; `PUT /screens/order` sets the order and which are enabled in one call), state, connections (secrets nested and write-only: the API returns secret names, never values), threads (agent turns stream as server-sent events; `GET /threads?days=30&limit=10&offset=…` pages recent ones), usage, and display (the active screen; pin one, or step to the next/previous). Data-layer exceptions are mapped to HTTP status codes once in `api/errors.py`. They call `db/`, `tools/`, `runtime/`, `llm/` and `display/` directly.
- **`auth/`** gets and maintains credentials: OAuth sign-in (PKCE, `state` nonce, `/oauth/callback`, code exchange), token refresh, and connecting remote MCP servers. It writes to the secrets table, tracks each connection's health status, runs periodic health checks, and publishes `system.connections` to dashboard state. Design: [AUTHENTICATION.md](AUTHENTICATION.md).
- **`tools/`** holds every kind of tool behind a single interface. See [Tools](#tools).
- **`runtime/`** contains:
    - the scheduler: an async task started from `main.py`'s lifespan that runs due `interval` automations.
    - the `Runner` (`scheduler.py`): one run at a time per automation; when a state key changes (from a run or `PUT /api/state`), starts the `on_change` automations watching it.
    - the executor: resolves `{"$state": key}` and `{"$now": ...}` inputs, calls the tool with its secrets, writes the output to state, with a timeout.
    - `triggers.py`: the trigger graph and cycle check.
    - `clock.py`: built-in `time.minute`, `time.hour`, `time.date` and `time.weekday` (0 = Monday) state in local time, written by the scheduler loop when the minute changes. Local time is the timezone picked in Settings (`PUT /api/settings/timezone`, else the system's), applied to the whole process through `TZ` at startup and on change.
- **`llm/`** holds everything LLM-related:
    - `client.py`: the only code that calls LLM providers. A small `LLMProvider` interface; only OpenAI (Responses API) for now. Set with `EINK_LLM_PROVIDER` / `EINK_LLM_MODEL` (default `gpt-6-luna`). The API key is the `openai_api_key` secret on a connection.
    - `usage.py`: every provider call reports its tokens and duration here, tagged with its caller (agent turn or automation), and it writes them to `llm_calls` with a cost. `main.py` gives it the database and price table at startup.
    - later, the judge.
- **`services/`** holds the logic that routers and agent tools share (validation beyond the models, the cycle check, starting `on_change` automations), the per-turn change journal and undo. It raises its own errors (`services/errors.py`), never `HTTPException`. Routers are thin wrappers over it; reads with no logic (lists) may still go straight to `db/`. Tools, namespaces and connections are in it too.
- **`agent/`** holds the conversational agent: the turn loop, the turn manager that runs turns in the background, hand-declared agent tools that call `services/`, and loadable skills (`automations` and `layout` so far). Design: [AGENTS.md](AGENTS.md).
- **`inputs/`** reads physical controls. `knob.py` adds up clicks until the knob is still, then calls back with the net count; the lifespan wires that to the selector and the display loop. Wiring and behavior: [HARDWARE.md](HARDWARE.md#knob).
- **`display/`** turns a screen plus current state into pixels on the panel:
    - `render.py` turns a screen and current state into the HTML page; `conditions.py` evaluates state conditions.
    - `summary.py` describes a screen in text for the agent: boxes, visible text, problems.
    - `selection.py` picks the active screen. Enabled screens are ordered by `priority`, highest first (the knob order; the top one is home). A screen whose `rules.when` holds takes over. A manual pick (web app or knob) is pinned for 15 minutes, unless a screen becomes triggered that wasn't when it was picked. The pin lives in memory on `app.state.selector`.
    - `screenshot.py` loads that page in Chromium (Playwright) at 800×480 and reduces the screenshot to the panel's gray levels (see [Rendering](#rendering)).
    - `frames.py`: the panel image of each enabled screen, kept in memory. It skips Chromium when a screen's HTML is unchanged (recapturing after 15 minutes for images behind the same URL). Once the active screen is on the panel, it captures the other enabled screens whose HTML changed, nearest in knob order first and pausing between pages for any update, so a switch needs no Chromium.
    - `loop.py`: the display loop, a task in the lifespan (only when there's a panel). It wakes only when poked: by the scheduler loop once each minute (after it writes `time.*` and runs due automations, through an `on_minute` callback the lifespan wires, so `runtime/` never imports `display/`), and at once on explicit actions (pin, next/previous, `POST /api/display/refresh`). Without the scheduler it updates only on those actions. The panel goes to sleep after 5 seconds without a refresh, since going to sleep holds up the next refresh for 2 seconds. Also, an exception never stops it. `GET /api/display` reports its last refresh under `panel`.
    - `refresh.py` picks the refresh: full for the first frame, on request, on each `EINK_DISPLAY_FULL_REFRESH_HOURS` boundary of local time (default 1: on the hour) if there were partials since the last full one (ghosting), and after 24 hours without any refresh; otherwise a partial of the changed box, or nothing if no pixel changed.
    - `driver.py`: the driver interface and a mock that writes `data/display.png`. `EINK_DISPLAY_DRIVER=auto` (default) uses `epd7in5_v2.py`, the Waveshare 7.5" V2 driver, on a Pi with SPI enabled, and runs no display loop elsewhere; set `mock` to try the loop off the Pi. Driver calls block, so they run in a thread.

## Import rules

- `api/` → `agent/`, `services/`, `auth/`, `tools/`, `runtime/`, `llm/`, `display/`, `db/`, `models/`
- `agent/` → `services/`, `llm/`, `auth/`, `tools/`, `runtime/`, `display/`, `db/`, `models/`
- `services/` → `auth/`, `tools/`, `runtime/`, `display/`, `db/`, `models/`
- `runtime/` → `auth/`, `tools/`, `db/`, `models/`
- `auth/` → `db/`, `models/`
- `llm/` → `tools/` (registry/catalog only), `db/`, `models/`
- `tools/` → `llm.client` (only), `db/` (loading HTTP/code tool definitions), `models/`
- `runtime/` → `llm.usage` (only, to tag an automation's LLM calls)
- `display/` → `db/`, `models/`
- `inputs/` → `display/`
- `models/` imports nothing from the app except constants in `config.py` (e.g. panel size). `config.py` imports nothing from the app.
- Nothing imports `api/`.
- `runtime/` never imports `display/` or `agent/`. The scheduler loop in the lifespan runs due automations, then calls `display/`.

## Tools

Every tool has the same shape, whatever its kind:

- `name` and `description`: what agents and tool search see
- a namespace (see below)
- input and output schemas as JSON Schema. Builtins derive theirs from Pydantic models, and MCP tools provide their own.
- the secrets it needs, listed by name
- `async run(inputs, secrets) -> output`

Callers (automations, the "test this tool" endpoint, agents) go through the registry and never care which kind they're calling.

| Kind | Where it lives | Examples |
|---|---|---|
| `builtin` | Python in `tools/builtin/`, in source control | weather, `rss_items`, `gmail_messages`, `llm_transform`, `panel_image` |
| `mcp` | A remote MCP server's tools, saved when it is connected; the server is the tool's `mcp` connection. Called by `tools/mcp.py` | Notion, GitHub |
| `code` | User- or LLM-written Python in SQLite, run by `tools/sandbox/` | an API the user describes to the agent, a custom scraper |

```
app/tools/
  base.py          # Tool interface + registry
  schema.py        # input defaults, output schema from a sample
  mcp.py           # generic remote MCP client on the MCP SDK: list_tools, call_tool
  images.py        # images as data: URLs; hide_images keeps their bytes out of LLM prompts
  builtin/
    weather.py
    rss.py         # rss_items: RSS/Atom feeds, merged newest first
    gmail.py       # gmail_messages: on the Google sign-in (see SignIn)
    llm_transform.py
    panel_image.py # panel_image: fit a picture to a box, black and white
    download.py    # checked downloads from URLs we didn't choose
    text.py        # HTML to plain text for summaries
  sandbox/         # runs code tools in Monty
    runner.py      # one run: fresh worker process, limits, JSON in and out
    fetch.py       # the only way out: hosts, methods, secrets, size limits
    connect.py     # sends a request only to an address that was checked (rss_items uses it too)
    addresses.py   # which IP addresses may be reached
```

- **Every tool belongs to a namespace** (a service or API, under ~10 tools). Agents get them as Responses API `namespace` entries with `defer_loading: true` plus `tool_search`, so namespace and tool descriptions are what make tools findable. Namespaces are separate from connections.
- **Images** travel as `data:` URLs. An MCP tool's image content (and image resources) is added to its output under `images`. In a code tool, `ctx.fetch` of an `image/*` response gives the code only a stand-in (`r.image`), kept out of the sandbox's memory and output limit, which the runner swaps for the data URL in the output (at most 3 images of 10 MB per run). `panel_image` turns one into a PNG at the size it is shown, thresholded (`drawing`) or dithered (`photo`), so the screenshot doesn't scale it again. The agent and `llm_transform` never see the bytes: `tools/images.hide_images` replaces each with a short note.
- **Builtins register themselves** with a decorator when imported. MCP and code tools are loaded into the registry from SQLite.
- **Builtins on a sign-in** set `sign_in = SignIn(provider, access)`. Their row has no connection: the executor uses the provider's `oauth` connection and fails with a clear message if there is none or it lacks that access.
- **Tools never read the secrets table.** The caller passes in the secrets each tool needs. This matters most for sandboxed code.
- **Secret names are descriptive**: `weather_api_key`, never a bare `api_key`.
- **LLM transformations are a tool** (`llm_transform`). Put one in its own `on_change` automation so it only runs when its input changes.
- **Sandboxed code runs in a separate process** with limits and no access to the app, DB or secrets. See [Code tools](#code-tools).
- **Credentials for OAuth and MCP tools** come from `auth/`. See [AUTHENTICATION.md](AUTHENTICATION.md).

## Code tools

**Built:** the sandbox (`tools/sandbox/`), approvals, and the agent's `test_code` and `create_code_tool`. They replaced the old declarative `http` tools; migration 0014 removes any that are left.

```python
async def run(inputs, ctx):
    r = await ctx.fetch(
        "https://api.example.com/trains",
        query={"stop": inputs["stop"]},
        headers={"Authorization": f"Bearer {ctx.secrets['example_token']}"},
    )
    return [t["minutes"] for t in r.json()["trains"]]
```

- **The code runs in [Monty](https://github.com/pydantic/monty)** (pinned), a Python subset with no file, network, environment or package access. Every run gets a new worker process, started with an empty environment.
- **`fetch` runs in our process**, so its checks are the security boundary. `url`, `method`, `headers`, `query` and `json` or `body` in; `status`, `ok`, `headers`, `text` and `json()` out. A non-2xx status is returned, not raised. A refused request raises `PermissionError`, a failed one `OSError`.
- **`config` declares what it may reach:** exact `hosts`, `methods` (GET only by default), and `allow_local` for other devices on the network. Redirects aren't followed. The address is checked and the connection goes to that same address. The Pi itself is never reachable: its API has no login.
- **`ctx.secrets[name]` is a random marker**, new each run, that `fetch` swaps for the secret after checking the host. Fetched text can't guess one. Only request header values are filled in unless `secret_places` declares `url`, `query` or `body`; using a marker elsewhere is refused. Code that encodes or hashes a secret (Basic auth, request signing) only has the marker, so that doesn't work. Logs, errors and results show markers as `<name>`. Secrets only go to their connection's hosts, over https, except to a local device with `allow_local`. Values echoed in a response are scrubbed, but an API that transforms one (base64, say) isn't caught.
- **Only JSON text crosses the boundary**, made inside the sandbox under its memory limit.
- **Limits:** 40 s in total, 5 s of execution, 48 MB, 20 requests (4 at once), 2 MB per response, 256,000 characters of output, 2 runs at once.
- **Monty isn't an OS sandbox.** If someone broke out of the interpreter, the worker runs as the app's user. Limiting the service with systemd or bubblewrap is still to do.

### Approvals

A code tool only runs as the user approved it. The executor takes the fingerprint (`models/approval.py`) of the row it is about to run and looks it up in `approvals`; if it isn't there, the tool is refused before its secrets are loaded.

- **The fingerprint covers** the source, hosts, methods, `allow_local`, `secret_places`, secret names, connection and input schema (its defaults are the inputs). Not the name or descriptions. Any other change, from anywhere, leaves the tool unapproved; there is no flag to reset.
- **A networked tool (one with `hosts`) needs more than its own approval.** The executor (`_check_approved`) also requires:
    - from an automation: that automation's approval. Its fingerprint covers the tool's, the inputs, the schedule, and where each state value it reads comes from, all the way back (`runtime/flows.py`): the tool and inputs of every automation that writes those keys, whatever wrote the value stored now (recorded with it), and any other writer except the user and the clock. Reading from fewer places than approved doesn't ask again. Otherwise an approved "send the news" could be fed something private.
    - called directly: inputs that are exactly the saved defaults, or a card for this one call (`agent/calls.py`). The web app's test button counts as the user's approval.
- **An automation that isn't approved** gets status `needs_approval`. Each run checks again; a refused run keeps the last value and doesn't mark it stale. Pausing and renaming never ask.
- **Tests** (`agent/tools/code.py`, `agent/drafts.py`): the user approves access and inputs, kept in memory for the turn. Only the code may change without asking again, approvals don't combine, and any method but GET is approved for one run. Within a turn, the approved test hosts can receive anything the agent knows, since it writes the code.
- **An approval is for one tool id.** Pre-generate the id of a new tool, ask with it, then create the tool with it. Rows have no foreign keys and undo doesn't touch them, so undoing an edit or a delete finds the earlier approval.
- **Only answering a card records one** (`TurnManager.answer_request`). `POST /api/tools` can save a code tool but not approve it. The API has no login, so anyone on the network can answer a card; a PIN is a future step.
- **The card** (`services/approvals.py`) is built from the tool, never the model's words: the code, a diff against what was last *approved* (not what is saved), permissions with what changed, warnings, and a test only if it ran exactly this code. Source with invisible or text-reordering characters is rejected.

## Rendering

A **widget** is a small HTML/CSS template (written by the agent, stored in SQLite). A **screen** is a list of **placements**: a widget in a pixel box (`x, y, w, h`) on the 800×480 panel, with an optional state condition and a `z` order. Layouts are stored in pixels. Grid snapping is a frontend (and `layout` skill guide) concern, so changing the grid never invalidates stored layouts. The Angular app does not render screens.

```
GET /render/{screen_id}
  → load the screen, its placements' widgets, and current dashboard state
  → drop placements whose condition is false (they leave a gap)
  → fill each widget template (Jinja2 SandboxedEnvironment, autoescape on)
  → position each in an absolutely-placed box, ordered by z
  → return a standalone 800×480 HTML page
```

Built: `display/render.py` and the route in `api/render.py` (mounted at `/render`, not under `/api`).

- **Template variables:** `state` (values by state key: `{{ state["weather.now"].temperature }}`), `width` and `height` of the box in pixels, and `now` (local `datetime`).
- **Missing state renders as nothing**, so a widget whose automation hasn't run yet is blank, not broken.
- **A template that fails** becomes a dashed box with the error; the other widgets still render.
- **Each widget is in its own shadow root**, so one widget's CSS can't affect another.
- **The page's Content-Security-Policy** (a `<meta>` tag, so it also applies in the screenshot) blocks scripts and all network access except `https:` images, so a template can show a picture whose URL is in state (`<img src="{{ state["music.now"].art_url }}">`). A template could leak state through an image URL; a backend image proxy would close that and isn't built. `data:` images are allowed too, for pictures stored in state (`panel_image` output).
- **Planned:** a built-in icon set templates use by name (with the `layout` skill), and later user uploads served from the backend.

- A widget can't be deleted while a screen places it.
- Placements are edited one at a time (`db/placements.py`); replacing the whole layout is a separate operation. Updating a screen never touches its placements.

- **Widget preview:** `GET /render/widgets/{widget_id}?w=&h=` renders one widget alone with current state at that size (default: its default size), for the catalog and the layout editor.
- **Preview:** the web app (the built Angular app, served by the same FastAPI server) shows `/render/{screen_id}` in an iframe.
- **Panel image:** `GET /render/{screen_id}.png` (`display/screenshot.py`) loads the same page in Chromium and returns a PNG reduced to the panel's gray levels (`EINK_PANEL_GRAY_LEVELS`, 2 or 4, default 2; the panel itself always gets 2). Each pixel goes to its nearest level so text edges stay sharp, except inside `<img>` elements, which are dithered so photos keep their shading. The display loop hands the 2-level image to the driver. 503 if Chromium isn't installed (`playwright install chromium`).
- **Measuring:** `measure` loads the same page and reports each placement's visible text and content size, for the agent's screen summary ([AGENTS.md](AGENTS.md#seeing-a-screen)).
- **Templates** are sandboxed: inline CSS, no JS, no external assets other than `https:` images.
- **Route order:** register `/render/...` and `/api/...` before the SPA's catch-all.
- **One browser, only while needed:** Chromium is started for the first capture, shared by any others in progress (the display loop captures all changed screens in one run), and closed after the last, so it holds no memory between refreshes. A slow image is given 10 seconds, then the page is captured without it.
