# Backend

Layout and rules for the FastAPI backend. For what the system does and why, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Layout

```
backend/
  app/
    main.py          # FastAPI app; lifespan starts the scheduler + Playwright browser
    config.py        # settings (paths, refresh interval, LLM model, etc.)

    models/          # Pydantic schemas: Tool, Namespace, Automation, Widget, Screen, Placement, StateEntry, Connection
    db/              # SQLite connection, schema/migrations, one repo module per entity
    api/             # FastAPI routers, one per resource
    auth/            # OAuth (PKCE, relay callback, token refresh), MCP server connect/registration
    tools/           # Tool interface + registry, builtin Python tools, HTTP + MCP executors, sandbox
    runtime/         # scheduler loop, automation executor
    llm/             # LLM client, layout + integration agents, judge, prompts
    display/         # Playwright screenshot, change detection, e-ink driver (+ mock)
  tests/
```

## Responsibilities

- **`models/`** is the source of truth for every artifact's shape. The same schemas define what `db/` stores, what `api/` validates, and the structured output the agents must produce. Agent output that doesn't validate is rejected before it's saved.
- **`db/`** is the only code that talks to SQLite. Each repo module reads and writes one entity using `models/` types. Secrets are stored apart from tool definitions. It keeps two connections in WAL mode: a locked writer for transactions and a lock-free read-only reader, so reads never see another coroutine's uncommitted writes. Opening a transaction inside another raises instead of deadlocking; pass the open `conn` to helpers.
- **`api/`** holds thin routers, all under `/api`: namespaces, tools, automations, widgets, screens (placements nested under each screen), state, connections (secrets nested and write-only: the API returns secret names, never values), and later agents and display. Data-layer exceptions are mapped to HTTP status codes once in `api/errors.py`. They call `db/`, `tools/`, `runtime/`, `llm/` and `display/` directly. There is no `services/` layer until routes get bloated.
- **`auth/`** gets and maintains credentials: OAuth sign-in (PKCE, `state` nonce, `/oauth/callback`, code exchange), token refresh, and connecting remote MCP servers. It writes to the secrets table, tracks each connection's health status, runs periodic health checks, and publishes `system.connections` to dashboard state. Design: [AUTHENTICATION.md](AUTHENTICATION.md).
- **`tools/`** holds every kind of tool behind a single interface. See [Tools](#tools).
- **`runtime/`** contains:
    - the scheduler: an async task started from `main.py`'s lifespan
    - the automation executor: runs each automation with its own timeout and error handling. Each step is a tool call through the registry. It gets each tool's secrets from `auth/` (refreshing tokens if needed), passes them in, and writes the results to dashboard state.
- **`llm/`** holds everything LLM-related:
    - `client.py`: the only code that calls the LLM provider. The `llm_transform` builtin tool uses it.
    - the agents (layout, integration, judge) and their prompts. They handle requests from users. Each agent turns a natural-language prompt into a validated tool, automation or screen. Agents only run when a user asks, never on a schedule. They read the tool registry to know what tools are available.
- **`display/`** turns a screen plus current state into pixels on the panel:
    - Playwright screenshots the backend's render route (see [Rendering](#rendering)) at 800×480 in black and white.
    - Change detection compares the result with the last push and skips the push if it's unchanged.
    - A driver interface has two implementations: the real e-ink driver, and a mock that writes a PNG to disk so you can develop off the Pi.

## Import rules

- `api/` → `auth/`, `tools/`, `runtime/`, `llm/`, `display/`, `db/`, `models/`
- `runtime/` → `auth/`, `tools/`, `db/`, `models/`
- `auth/` → `db/`, `models/`
- `llm/` → `tools/` (registry/catalog only), `db/`, `models/`
- `tools/` → `llm.client` (only), `db/` (loading HTTP/code tool definitions), `models/`
- `display/` → `db/`, `models/`
- `models/` imports nothing from the app except constants in `config.py` (e.g. panel size). `config.py` imports nothing from the app.
- Nothing imports `api/`.
- `runtime/` never imports `display/` or the agents in `llm/`. The scheduler loop in the lifespan runs due automations, then calls `display/`.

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
| `builtin` | Python in `tools/builtin/`, in source control | weather, Google Calendar, Gmail, `llm_transform` |
| `http` | Declarative definition in SQLite, run by `tools/http.py` | an API the user describes to the integration agent |
| `mcp` | Remote MCP server config in SQLite, tool list cached there, called by `tools/mcp.py` | Notion, GitHub |
| `code` (future) | User- or LLM-written Python in SQLite, run by `tools/sandbox/` | a custom scraper |

```
app/tools/
  base.py          # Tool interface + registry
  http.py          # executor for declarative HTTP tools
  mcp.py           # generic remote MCP client: list_tools → cache, call_tool
  builtin/
    weather.py
    google_calendar.py
    gmail.py
    llm_transform.py
  sandbox/         # future: runner for user code
```

- **Every tool belongs to a namespace**: a group named for a service or API ("the things you can do with X"), with its own description. Agents get tools as Responses API `namespace` entries with each function set to `defer_loading: true`, plus the hosted `tool_search` tool. The model sees only namespace names and descriptions until it loads one, so namespace and tool descriptions are what make tools findable. Keep each namespace under ~10 tools. Namespaces are separate from connections: connections handle auth, a keyless API still needs a namespace, and two accounts for one service share one. Stored namespaces live in the `namespaces` table; builtins declare theirs in code.
- **Builtins register themselves** with a decorator when imported. HTTP and code tools are loaded into the registry from SQLite.
- **Tools never read the secrets table.** The caller passes in the secrets each tool needs. This matters most for sandboxed code.
- **Secret names are descriptive.** Name a secret for the service and kind of credential (`weather_api_key`, `todoist_api_key`), never a bare `api_key` or `token`. Agents read these names when creating tools and automations and when telling the user what to enter, so a name has to make sense without its connection beside it.
- **LLM transformations are a tool** (`llm_transform`), not a special automation step. To the automation executor, every step is just a tool call.
- **Sandboxed code runs in a separate process**, with timeouts and resource limits and no access to the app, DB or other secrets. It is never `exec`'d in the server process.
- **Credentials for OAuth and MCP tools** come from `auth/`. See [AUTHENTICATION.md](AUTHENTICATION.md).

## Rendering

A **widget** is a small HTML/CSS template (written by the layout agent, stored in SQLite). A **screen** is a list of **placements**: a widget in a pixel box (`x, y, w, h`) on the 800×480 panel, with an optional state condition and a `z` order. Layouts are stored in pixels. Grid snapping is a frontend (and layout-agent prompt) concern, so changing the grid never invalidates stored layouts. The Angular app does not render screens.

```
GET /render/{screen_id}
  → load the screen, its placements' widgets, and current dashboard state
  → drop placements whose condition is false (they leave a gap)
  → fill each widget template with state, width, height (Jinja2 SandboxedEnvironment, autoescape on)
  → position each in an absolutely-placed box, ordered by z
  → return a standalone 800×480 HTML page
```

- Placements reference widgets by id, so editing a widget updates every screen that uses it. A widget can't be deleted while a screen places it.
- Each placement has its own id and is edited on its own (`db/placements.py`: add, partial update, remove), so a drag or a targeted agent edit touches one row and concurrent edits don't overwrite each other. Replacing the whole layout is a separate, explicit operation. Updating a screen's own fields never touches its placements.

- **Preview:** the web app (the built Angular app, served by the same FastAPI server) shows `/render/{screen_id}` in an iframe.
- **Display:** Playwright loads the same URL, takes a screenshot, converts it to 1-bit, and hands it to the driver. The preview and the panel are always the same page.
- **Self-contained templates:** inline CSS, no JavaScript, no external fonts or assets. Rendering should work offline and need no waiting before the screenshot.
- **Sandbox the templates:** they are LLM-generated, so they never get access to Python objects beyond the state passed in.
- **Route order:** register `/render/...` and `/api/...` before the SPA's catch-all static route, so the web app doesn't swallow them.
- **One browser:** launch a single Playwright browser at startup and reuse it for every refresh.
