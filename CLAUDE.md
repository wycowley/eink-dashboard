## What this is

A self-hosted e-ink dashboard platform for **non-technical users**. A Raspberry Pi (≈2GB) drives a ~7.5" e-ink display and serves a web app on the local network. From the web app, users describe in natural language what they want, and LLM agents generate the layouts, integrations, and scheduled automations. The user should never need to understand the internals.

## Planned stack

- **Backend:** Python + FastAPI. Serves the API _and_ the built web app to the LAN.
- **Frontend:** Angular app (standalone components, signals, no SSR) in `frontend/`, built to static files that the FastAPI server serves. Layout and layering rules: [frontend/README.md](frontend/README.md).
- **Storage:** SQLite on the Pi (user data, screens, tools, automations, secrets, dashboard state).
- **Process manager:** runs automations on schedules and drives e-ink refreshes. Runs as an async background task **inside the FastAPI process** (started from the app lifespan), not as a separate service. Blocking work (sync HTTP clients, rendering, SPI writes to the panel) must be awaited asynchronously or offloaded to a thread so it doesn't stall API requests. An exception in one automation must not kill the scheduler loop.
- **Hardware target:** Raspberry Pi with limited RAM (2GB). Keep dependencies and memory footprint modest. Panel pins, the planned screen-switching knob and the voice mic: [docs/HARDWARE.md](docs/HARDWARE.md). Setting up and deploying to the Pi: [docs/DEPLOY.md](docs/DEPLOY.md).

Backend directory layout and import rules: [docs/BACKEND.md](docs/BACKEND.md).

## Core data model (the big picture)

Everything flows through **dashboard state**. Keep the boundaries between these four concepts clean:

1. **Tools**: callable units behind one interface. They come in three kinds: `builtin` (Python in source control: weather, Google Calendar/Gmail, LLM transform), `http` (declarative API-call definitions in SQLite), and `code` (future: sandboxed user code). They are _not_ run on their own. They are a toolkit that agents use when building automations and answering questions. If the tool count grows, add tool search rather than loading every tool into the context window.
2. **Automations**: one tool call each, triggered by interval, manually, or `on_change` of state keys. They **always write their result into dashboard state** and can read state as input (`{"$state": key}`) and the current time (`{"$now": ...}`). Multi-step work is a chain of automations through state.
3. **Dashboard state**: the only data screens can read. Raw values (weather, next train, email list) and computed values (summaries) both live here.
4. **Screens**: layouts that render state to the e-ink display. A screen is a canvas of placed **widgets** (reusable templates in pixel boxes) that users can drag around. Multiple screens can be swapped (e.g. per day). Widgets (and whole screens) can be conditional on state.

Data flow: `Tools → Automations → Dashboard state → Screens → e-ink`.

Screens must never call tools or APIs directly, and automations must never render. Keep that separation.

## LLM roles

LLMs appear at several layers. Keep them distinct in code:

- **Agent**: one conversational loop with loadable skills (integrations, automations, layout). It builds artifacts through the same services layer (`services/`) the API routes use, calls the user's tools directly, and can put an answer straight on the display. Its changes are undoable per turn. Design: [docs/AGENTS.md](docs/AGENTS.md).
- **Runtime LLM steps**: inside automations (e.g. "summarize weather every 30 min").
- **LLM-as-a-judge** (optional): evaluates generated screens and integrations for quality.

Generated artifacts (tools, automations, screens) are data stored in SQLite, not code written to disk. Only builtin tools are code in the repo. Users must be able to **test** a tool, automation, or screen in the web app before syncing it to the display.

## E-ink constraints

- Refresh at most ~once per minute, or on explicit user actions.
- **Skip the refresh if the rendered output/state hasn't changed.** If a screen shows current time, it legitimately changes each minute.
- Design rendering for a monochrome, 800x480 pixels panel.

## Secrets

Users enter their own API keys in the web app. Secrets are stored separately from tool definitions and injected at execution time. Never inline secrets into generated tool definitions, state, or LLM prompts. OAuth goes through a static relay page on Firebase Hosting (`relay/`) with PKCE. Only remote MCP servers are supported, through the MCP Python SDK. Details: [docs/AUTHENTICATION.md](docs/AUTHENTICATION.md).

## Stretch goals (don't build unless asked)

Generic OAuth for arbitrary providers, and user/LLM-authored custom code tools with sandboxing and verification. Keep the tool interface ready for code tools, though.

Google OAuth is **not** a stretch goal. The Gmail and Calendar builtins need it.
