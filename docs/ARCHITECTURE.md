# Architecture

Design reference for the e-ink dashboard platform.

## Goal

Let someone with no coding background build their own e-ink display: what it shows, where the data comes from, and how often it updates, all by talking to LLM agents in a web app on their home network.

## Components

All components run on a single Raspberry Pi (≈2GB model).

| Component             | Role                                                                                                                                          |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| E-ink display (~7.5") | Output device. Slow, low-power, refreshed sparingly.                                                                                          |
| FastAPI web server    | Exposes the API, serves the Angular web app to the LAN, connects the data layer to the display.                                               |
| Angular web app       | Lets users create and test screens, tools, and automations with agent help, see current state and what's on the display, and manage API keys. |
| SQLite                | Stores users, screens, tools, automations, secrets, and dashboard state.                                                                      |
| Process manager       | Runs automations on schedules and decides when to refresh the display.                                                                        |

Backend code layout: [BACKEND.md](BACKEND.md).

## Data model

```
Tools ──used by──▶ Automations ──write──▶ Dashboard state ──read by──▶ Screens ──▶ e-ink
  ▲                     ▲                                                  ▲
  └──────────── agent ──┴──────────────────────────────────────────────────┘
```

### Tools

Callable units that share one interface (name, description, input/output schema, required secrets, `run`). There are four kinds:

- **builtin**: Python tools in source control. At minimum: weather, Google Calendar, Gmail, and LLM transformations.
- **mcp**: a remote MCP server's tools, saved when the server is connected.
- **code**: user- or LLM-written Python, stored in SQLite and run in a sandbox ([BACKEND.md](BACKEND.md#code-tools)). The user approves each one.

Tools don't run on their own. Agents and automations call them.

### Automations

A trigger plus **one** tool call (an LLM transformation is a tool too). **Output always goes to dashboard state.** Inputs can read state with `{"$state": "<key>"}` and the run time with `{"$now": {"offset": "7d", "start_of": "day"}}`.

Triggers: `interval` (every N seconds), `manual`, or `on_change` (whenever one of the listed state keys gets a _different_ value). Multi-step work is a chain of automations connected through state:

```
fetch emails      every 5 min                      → email.latest
summarize emails  on change of email.latest        → email.summary   (input: {"$state": "email.latest"})
```

Rewriting an identical value isn't a change. Trigger loops are rejected on save.

### Dashboard state

The single source of data for display. It holds both raw data (an email list, train times) and computed data (an LLM summary of those emails). Screens may read only from state.

### Screens

A screen is a canvas of **widgets**: small reusable templates that read state. Each widget is placed in a pixel box, and users can drag and resize widgets in the web app. Supports:

- multiple screens with scheduling (e.g. a different screen per day)
- conditional widgets that appear only when a state condition is true (e.g. a "new mail" badge), drawn over others by z-order
- conditional screens for whole-display takeovers

## LLM usage

| Where          | What it does                                                                                                                                                                                |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Agent          | One conversational loop with skills (integrations, automations, layout) that also calls the user's tools directly and can put an answer straight on the display. See [AGENTS.md](AGENTS.md) |
| Automations    | Runtime summarization/transformation (`llm_transform`)                                                                                                                                      |
| LLM-as-a-judge | Optional quality check on generated artifacts                                                                                                                                               |

Every LLM call is recorded with its tokens and cost.

## Process manager and refresh policy

- Run due automations, then re-render the active screen.
- Push to the e-ink display at most about once per minute, or immediately on user-triggered actions.
- Refresh by using playwright to capture the rendered screen, take a screenshot of it, and upload it to the e-ink display.
- If the rendered result hasn't changed since the last push, skip the refresh.
- Runs as an async task inside the FastAPI process. Each automation run has its own timeout and error handling.

## User workflow

1. Enter API keys and secrets.
2. Describe an integration → the agent generates tools and an automation → test it in the app.
3. Describe a layout → the agent generates a screen → preview it against current state.
4. Sync to the display.

## Next up

Gaps to close soon, before the stretch goals.

- Support for images to be displayed - see best ways to store data in state moreso than just text, see how that is best handled in the agent. With that, potentially conditional things based on lists (what's changed within a list, something like that, rerun state changes on just that)
- **Richer conditions for screens and widgets.** A condition is one state key compared once (`exists`, `truthy`, `eq`, `ne`, `gt`, `lt`), so it can't say "between 7 and 9 AM" or "weekdays only", and the agent fails when asked. Add `all` / `any` / `not` to combine conditions, `gte` / `lte` and `in`, and time-of-day ranges that can cross midnight (e.g. 22:00–06:00), using the existing `time.*` state. Then teach the `layout` skill to use them.
- **Human in the loop for tools with side effects.** Tools that change things outside the dashboard (send an email, create an event, post to an API) carry a flag. Before running one, the agent's turn pauses and the chat shows what it is about to do, with Approve / Decline. It works like the key card: the turn waits, and the model gets back only the user's decision. Automations can't run flagged tools unattended unless the user allowed that when creating them. Code tools already ask for this (methods other than GET are on their approval card); MCP tools with side effects still need it. The card itself is built (`ask_user` with an approval card, see [AGENTS.md](AGENTS.md#asking-the-user)); the flag and the pause in the loop are not. MCP tools take the flag's default from their annotations: a tool without `readOnlyHint` counts as having side effects.
- **Viewing pricing.** Every LLM call is recorded with its cost (`llm_calls`, `GET /api/usage`, per-turn usage in `turn_finished`), but only the admin page logs it. Show the cost of each turn and thread in the chat, and add a usage view: totals by day, by source and by automation, with the projected daily cost of interval automations that use `llm_transform`. Later: the optional daily budget from [AGENTS.md](AGENTS.md#usage-and-cost).

- **Agent panel polish.** The markdown renderer doesn't render links yet; show them as real links (opening in a new tab). The message box should grow with the text instead of staying one line.
- **Integrations skill wording.** The `integrations` guide, tool descriptions and step labels in the chat work but need another pass: plainer words for the user, and clearer steps for the model.
- **Drop `store=False` for agent calls.** Today nothing is kept on OpenAI's side, so every response's reasoning comes back as `encrypted_content` and is sent back on each call. Let OpenAI store responses and continue from the previous one instead. The Pi still keeps its own copy of every item for reopening and replay. This changes the "the Pi's copy is the only copy" rule in [AGENTS.md](AGENTS.md#threads).
- **Cut the agent's input tokens.** A simple HTTP integration thread took 30 calls and ~1M input tokens, mostly from re-sending the same things:
    - Reword the guides' "look first" steps, which make the agent re-list and re-read everything every turn (the base prompt now says earlier results stay valid). Possibly tell the model what changed since its last turn, from the journal and state timestamps.
    - Smaller tool results: `read_state` without a prefix lists keys instead of dumping every value; `test_code` and `test_tool` previews cut to about 1.5k characters plus the schema.
    - Trim long tool results once, when their turn ends, and store the trimmed version, so the history stays stable for caching. Don't rewrite old items on every turn.
    - Fewer steps: e.g. `create_http_tool` runs the tool once and returns the result.
    - Trim tool schemas and descriptions, starting with `layout` (12k characters).

## Stretch goals

- Generic OAuth integrations for arbitrary providers. Google OAuth is in scope for the Gmail and Calendar builtins.
- Custom code tools with sandboxing and automated verification

## Decisions

- **2026-10-30:** The process manager is an async task inside the FastAPI process.
- **2026-10-30:** OAuth goes through a GitHub Pages relay with PKCE, using project-owned OAuth apps. See [AUTHENTICATION.md](AUTHENTICATION.md).
- **2026-10-30:** Remote MCP servers only, no local stdio servers.
- **2026-11-03:** Screens are lists of placed widgets, stored in pixels. The snapping grid is a frontend concern.
- **2026-11-05:** The web app is Angular, built to static files and served by FastAPI.
- **2026-11-08:** Automations are one tool call each and chain through state via `on_change` schedules.
- **2026-11-09:** One agent with loadable skills replaces the separate layout and integration agents. Its builder tools and the API routes are thin wrappers over a shared operations layer (`ops/`). Agent changes are journaled and undoable per turn; threads and LLM usage are stored in SQLite. See [AGENTS.md](AGENTS.md).
- **2026-11-11:** The shared layer is named `services/` (was `ops/`). Tools, namespaces and connections move into it with the `integrations` skill.
- **2026-11-19:** The OAuth relay moves from GitHub Pages to Firebase Hosting, so the repo can stay private. MCP clients carry the Pi's callback in their registered `redirect_uri`; our own OAuth apps carry it in `state`. See [AUTHENTICATION.md](AUTHENTICATION.md#oauth-relay).
- **2026-11-19:** MCP uses the official MCP Python SDK (pinned), whose OAuth client runs sign-in through the relay with an `ask_user` sign-in card. The backend moved from `httpx` to `httpx2` (the SDK, `openai` and starlette's test client already used it), so there is one HTTP library.
