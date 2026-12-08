# Agents

Design for the conversational agent. Status: **steps 1 to 5 and the API-key and MCP parts of step 7 of the [build order](#build-order) are built** (the loop, threads, streaming, usage recording, read-only tools, calling the user's tools, the services layer, the change journal and undo, skill loading, and the `automations`, `layout` and `integrations` skills), and OAuth sign-in to the project's providers. `show_on_display` is not.

## Summary

- **One agent loop**, not one agent per job. A request like "show my next train" crosses tools, automations, widgets and placements, and the user shouldn't have to pick an agent.
- **Skills** are loaded on demand: a guide (prompt text) plus a group of tools.
- **Agent tools and API routes share one services layer.** The logic lives once in `services/`; routers and agent tools are both thin wrappers over it.
- **Every change is journaled and reversible** per turn.
- **Threads are stored in SQLite** and can be reopened or replayed.
- **Every LLM call is recorded** with tokens and cost.

`llm_transform` (runtime step inside automations) and the judge are not part of the agent. They are single calls with no conversation.

## What the user can ask for

| Request                                                                      | Skill                              |
| ---------------------------------------------------------------------------- | ---------------------------------- |
| Add an API as a tool, enter a key, sign in with OAuth, connect an MCP server | `integrations`                     |
| Create or edit automations                                                   | `automations`                      |
| Create or edit widgets; change where, when and how they are placed           | `layout`                           |
| Put an answer straight on the display                                        | none: `show_on_display` is always available |
| Use connected tools directly ("what's on my calendar tomorrow?")             | none: user tools via `tool_search` |

The agent writes `code` tools: Python run in [the sandbox](BACKEND.md#code-tools), reviewed by the user. Builtins stay Python in source control.

## The loop

```
user message
  → build request: base prompt + loaded skill guides + thread history + tools
  → model responds
  → run each tool call, append results          ┐ repeat until no tool calls
  → model responds                              ┘ or the step cap is hit
  → final text; turn closes with its change list and usage
```

- `llm/client.py` gains a second method next to `complete()`: input items and tools in, output items and usage out.
- A turn has a step cap. Hitting it ends the turn with a message, not an error.
- The loop streams to the web app over SSE: text, tool activity, UI actions, and the final change list and usage.

## Tools the agent sees

Two sets. Keep them separate in code.

### User tools

Everything in the tool registry (weather, calendar, MCP tools), loaded fresh at the start of each turn by `agent/user_tools.py`. Sent as Responses API `namespace` entries with `defer_loading: true` plus hosted `tool_search`, as already planned in [BACKEND.md](BACKEND.md#tools). The loop runs them through the executor's `call_tool`, which injects secrets and scrubs them from errors; the model never sees secret values.

- `llm_transform` is left out: the agent is already an LLM.
- A function definition has no field for what a tool returns, so each description ends with a `Returns:` line built from the tool's output schema (top-level fields and types).
- A call that arrives with a namespace goes to a user tool; one without goes to an agent tool.
- A user tool call has the same timeout as an automation run.

A code tool with network access asks before a call whose inputs aren't its saved defaults (`agent/calls.py`). Planned: the same for MCP tools that aren't read-only, which run without asking today.

### Asking the user

An agent tool can pause the turn to show a card in the chat with `ctx.ask_user(request)`. The turn waits (`user_request_timeout_seconds`, 15 minutes) and the tool gets back one word; the model never sees what the user typed.

| Kind       | Card                                                    | Results                             | Used by                               |
| ---------- | ------------------------------------------------------- | ----------------------------------- | ------------------------------------- |
| `secret`   | secure key input, the hosts it may be sent to           | `saved`, `approved` (hosts only)    | `request_api_key`                     |
| `approval` | title, summary, detail rows, optional warning, optional code to review (approving it records [the approval](BACKEND.md#approvals)); Approve / Decline | `approved`, `declined`     | `connect_mcp_server`, code tools, their automations and calls, `llm_transform` automations (on create or when the prompt changes; records nothing) |
| `sign_in`  | opens the provider's page in a new tab; closed by `/oauth/callback` | `approved` (signed in), `declined` (refused on the provider's site) | `connect_mcp_server` |

Every kind can also end `cancelled` (a skipped key) or `timed_out`.

- The stream sends `user_request` and `user_request_closed`. `GET /threads/{id}` returns the waiting card as `pending_request`, so a reloaded page shows it again.
- The web app answers with `POST /threads/{id}/requests/{request_id}` (a secret's `value`, nothing for an approval) or `/cancel`.
- The backend fills an approval card from what it checked itself, never from the model's own words, so a prompt-injected agent can't describe one thing and do another.
- A `sign_in` card's id is the sign-in's OAuth `state`. The web app can only cancel it; the relay's callback closes it.

### Builder tools: wrappers over the services layer

The agent and the web app must not have two copies of the logic (validation, the trigger cycle check, starting `on_change` automations). That logic lives in `services/`, not the routers: plain async functions that take the db, the runner and the `models/` types.

```
api/ routers ──┐
               ├──▶ services/ ──▶ db/, runtime/, tools/, display/
agent tools  ──┘
```

- **Routers** stay REST-shaped for the web app: parse the request, call an op, map errors to status codes.
- **Agent tools** are declared by hand in `agent/tools/`, a few lines each: a name, a description written for the model, a Pydantic input model, and a call into `services/`. They reuse `models/` types where the shape fits.
- **Errors** from `services/` (`services/errors.py`, e.g. `NotFound`, `TriggerCycle`) are returned to the model as the tool result, so it can fix its own mistakes.
- **No tool** reads or writes secret values.

We don't generate tools from the routes. REST shapes are poor tool shapes (full-replace `PUT`s, many small calls per task), and translating OpenAPI schemas into tool schemas is fragile.

Agent tools are shaped for tasks instead. Where the API shape doesn't fit, the agent gets its own, built from the same services:

| Agent tool | Why it differs from the API |
| --- | --- |
| `update_automation(id, changes)` | Partial update (`services.automations.patch`); the API's `PUT` is a full replace |
| `run_automation(id)` | Returns the run status and the value written to state, so the model can check its work |
| `edit_widget_template(id, old, new)` | Find-and-replace, so a small tweak doesn't re-emit the whole template |
| `update_widget(id, changes)` | Partial update (`services.widgets.patch`); the API's `PUT` is a full replace |
| `place_widget(...)` | Width and height default to the widget's default size |
| `view_screen(id)` | The screen as text (see [Seeing a screen](#seeing-a-screen)); every layout edit returns it too |
| `show_on_display(content, duration)` | A state write with an expiry (see below) |

A few tools aren't data operations at all:

| Tool                               | What it does                                                                          |
| ---------------------------------- | ------------------------------------------------------------------------------------- |
| `load_skill(name)`                 | Returns the skill's guide and adds its tools to the next request                      |
| `run_code(source, hosts, inputs, …)` | Runs Python once without saving it; same sandbox and approval as `test_code` (no card unless it has hosts). For one-off calculations |
| `request_api_key(service, secret_name, hosts, …)` | UI action: the chat shows a secure input and the turn waits. The model gets back `saved`, `approved`, `cancelled`, `timed_out` or `already_set` ([details](AUTHENTICATION.md#entering-an-api-key)) |
| `start_oauth(provider, access)`    | UI action: sign-in card for one of the project's providers. The model gets back the connection, the access allowed, and how to use the token ([details](AUTHENTICATION.md#oauth-providers)) |

## Skills

A skill is a markdown guide plus a list of agent tools, both in `agent/skills/`. The base prompt lists each skill in one line; the model calls `load_skill` when it needs one.

A skill holds everything about its subject, reads and edits, so the tools sent on every request stay few. The model can't edit before it has read the guide.

- **Always available:** `load_skill`, `tool_search` (user tools), `show_on_display`, `read_state` and `run_code`. Nothing else: list and get tools for automations, tools, widgets and screens live in their skills.
- There is no tool that lists every user tool: that would undo what tool search is for. Skills find tools through `tool_search` like any other request. `llm_transform`, hidden from search, is described in the `automations` guide.
- **On `load_skill`:** the guide comes back as the tool result, so it stays in the thread history. The skill's tools are added from the next step of the same turn.
- **Loaded skills stay loaded** for the rest of the thread and when it is reopened. They aren't stored separately: a thread's loaded skills are the `load_skill` calls in its history, and the loop rebuilds the tool list from them every step.
- **The model is told what is loaded.** Once a skill is loaded, the instructions end with the list of loaded skills, and `load_skill` on one of them returns "already loaded" instead of the guide again. The list changes only when the tool list does, so it costs no extra prompt-cache misses.
- Builder tools don't use `tool_search`: it can surface one tool by keyword without its guide.

| Skill          | Guide covers                                                                            | Tools cover                                                  |
| -------------- | --------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `integrations` | Researching an API, writing and testing code, namespaces, secret naming, failures, OAuth sign-in, MCP servers | `list_integrations`, `get_tool`, `request_api_key`, `start_oauth`, `connect_mcp_server`, `test_code`, `create_code_tool`, update/delete tool, `test_tool`, `undo_changes`, hosted `web_search` |
| `automations`  | Triggers, `{"$state": key}` and `{"$now": ...}` inputs, chaining through state, when to use `llm_transform` | list, get, create, update, delete, run now, `undo_changes` |
| `layout`       | 800×480 four-gray design rules, template rules, grid, conditions                        | screens, widgets, placements, `view_screen`, `undo_changes` |

Planned: the web app can preload a skill and a focus object. "Edit with AI" on a widget starts a thread with `layout` loaded and that widget in context, by writing a `load_skill` call and its result into the new thread. It is the same agent.

### Seeing a screen

The model checks its layout from a text summary, not an image: reading a picture is slower and a small model judges it poorly. `view_screen` returns the summary, and so does every tool that changes a screen, a placement or a placed widget, so the model sees the effect of each edit without another call.

```
Screen "Home" (83f3…), 800x480, enabled, priority 0, no trigger
Placements, back to front:
- placement 0f14…: widget "Weather" (790b…) at x=20 y=20, 440x220, z=0
  shows: "52°F Clear Sky Provo · feels like 49° · 54% humidity"
  reads state: weather.provo
- placement 90bc…: widget "Next train" (a8b7…) at x=480 y=20, 300x80, z=0
  shows: "Next train to Salt Lake Central, then 8:12 and 8:42"
  PROBLEM: content is 300x105, larger than its 300x80 box, so it is cut off
  reads state: train.next
  PROBLEM: these state keys don't exist: train.next
2 problem(s) to fix.
```

Built in `display/summary.py`:

- Boxes, order and conditions come from the stored placements; a placement whose condition is false is listed as hidden.
- Visible text and the content's real size are read from the page loaded in Chromium (`display/screenshot.py: measure`). No screenshot is taken.
- Template errors and the state keys a template read come from the renderer.
- Overlaps are computed from the boxes.
- Lines marked `PROBLEM:` are what the guide tells the model to fix before finishing.

Not built: returning the image as well, for judging looks. Add it only if the text proves insufficient.

### Showing content on the display

Screens only read state, and that still holds. `show_on_display` writes `agent.answer` (content plus an expiry) to dashboard state. A conditional takeover screen renders it while it is unexpired.

This path should be as fast as possible:

- It is not a skill. The tool is always available and its few lines of guidance are in the base prompt, so there is no `load_skill` round trip.
- It counts as a user action: the panel refreshes immediately, outside the once-a-minute limit.
- The takeover screen is a fixed built-in template, so the model sends only the content, never a layout.

## Secrets

Unchanged from [AUTHENTICATION.md](AUTHENTICATION.md): secret values never enter prompts, tool arguments, tool results or stored threads. The agent can see secret _names_ and connection status, and can ask the user for a value through a UI action.

## Reversibility

Agent edits apply immediately. Failed attempts must not pile up, so every turn can be undone.

- Mutating services take an optional `journal` (`services/journal.py`). The agent passes its turn's journal (`ToolContext.journal`); the API passes none. Each entry records the entity (`automation`, `widget`, `screen`, `placement` or `state`), its id, the value before and the value after. Only changes that happened are recorded: a failed call or a state write of the same value records nothing.
- Journaled values never contain secrets. Connections and secret values are not journaled.
- A turn ends with its **change list** in the chat (created / changed / deleted, in `turn_finished`) and an **Undo** button (`POST /api/threads/{id}/turns/{turn_id}/undo`, 409 while the thread has a turn running).
- Undo (`services/undo.py`) walks the journal backwards: delete what was created, restore what was changed or deleted. Restores keep the original id; a deleted screen comes back with its placements. Undoing a screen edit restores only the screen's own fields.
- Undoing a created automation waits for a run in progress, then also removes its output key if that automation wrote it (the value's `source`). A restored automation is cycle-checked again and started if its inputs exist.
- If an item was edited by hand after the turn, undo skips it and says so. Only user-editable fields count; run status and timestamps don't. A change that can't be put back (its screen is gone, its widget is placed by hand, it would make a trigger loop) is skipped the same way. Skipped changes stay pending and can be undone later.
- The agent can undo its own turn's changes when an attempt fails, before trying again (`undo_changes`, which comes with every skill that edits).
- Not reversible: side effects of user tools (a sent email). Those need confirmation up front.

## Threads

Separate threads per task; each keeps its own context.

```
threads        id, title, created_at, updated_at
turns          id, thread_id, status, error, started_at, finished_at
thread_items   id, thread_id, turn_id, item (JSON, as sent to / received from the model), created_at

agent_changes  id, turn_id, seq, entity, entity_id, before (JSON), after (JSON), undone_at

```

- A turn runs as a background task, one at a time per thread. It keeps running if the browser disconnects, and can be stopped.
- Turn status is `running`, `completed`, `failed` or `cancelled`. Turns still `running` at startup are marked failed.
- A thread with no title takes its first message as the title.

Items are stored verbatim, so a thread can be reopened, continued, or replayed for debugging. Requests use `store=False`; the Pi's copy is the only copy.

Threads are not compacted. When a thread's context passes 100,000 tokens, the web app nudges the user to start a new thread.

## Usage and cost

Every provider call is recorded, from the agent and from automations alike. `llm_transform` on a short interval is the likeliest silent cost.

```
llm_calls   id, at, source (agent | automation | other), thread_id, turn_id, automation_id,
            model, input_tokens, cached_input_tokens, output_tokens, reasoning_tokens,
            duration_ms, cost_usd, error
```

- Recorded in one place: `llm/client.py` reports every call to `llm/usage.py`, which writes the row. `main.py` gives it the database and price table at startup. The agent loop and the automation executor set who is calling.
- `cost_usd` is computed when the row is written, from a per-model price table in config (`EINK_LLM_PRICES`). It ships with `gpt-6-luna` at $0.10 input, $0.01 cached input and $0.50 output per million tokens. A call to a model with no price is recorded with tokens but no cost, and counted as unpriced.
- Usage rows have no foreign keys, so they outlive the thread or automation they came from.
- `other` is any call outside a turn or automation run, such as testing a tool by hand.

Where the user sees it:

- **Chat:** tokens and cost per turn and per thread (`GET /api/threads/{id}`, and the `turn_finished` event).
- **Usage page:** totals by day, by source, and by automation (`GET /api/usage`). Planned: a projected daily cost for interval automations.
- **Budget (planned):** an optional daily cap. When reached, LLM automations pause and the agent says why it can't run.

## Code layout

```
app/services/    # shared logic behind routers and agent tools, one module per entity
  errors.py      # NotFound, TriggerCycle: mapped to status codes in api/errors.py
  journal.py     # the per-turn change journal
  undo.py        # undo a turn
app/agent/
  loop.py        # one turn: model call, tool calls, repeat
  turns.py       # runs turns as background tasks, streams their events
  prompt.py      # base instructions
  user_tools.py  # the user's tools as deferred namespaces + tool_search
  tools/         # agent tool declarations: read.py (always on), one module per skill
  skills/        # the skill list, `load_skill`, and one guide (.md) per skill
app/llm/
  client.py      # complete() and respond() (tool calling, streaming); reports usage
  usage.py       # caller tagging, writes llm_calls rows, cost
app/api/
  threads.py     # threads, turns (SSE), stop, change list, undo
  usage.py
```

Tools and namespaces (`services/tools.py`, journaled) and connections (`services/connections.py`, never journaled) go through `services/` too.

A skill can carry provider-hosted tools (`Skill.hosted_tools`); `integrations` adds the Responses API's `web_search`, so it is only paid for while connecting a service.

`services/` may import `runtime/`, `tools/`, `display/`, `auth/`, `db/` and `models/`. `agent/` may import `services/` and `llm/` as well. Only `api/` and `main.py` import `agent/`. Neither `services/` nor `agent/` imports `api/`.

## Build order

1. Tool-calling client, usage recording, threads, the loop, SSE. **Done.**
2. User tools via `tool_search` (the personal-agent case; the registry already exists). **Done**, except the confirm step for tools with side effects.
3. Move router logic into `services/` (automations, widgets, screens, state), with the journal and undo. **Done.**
4. Skill loading and the `automations` skill. **Done.** It can only use tools that exist (weather, `llm_transform`) until step 7.
5. `layout` skill and `view_screen`. **Done.** Not yet tried against the live model. A built-in icon set is still to add.
6. `show_on_display` and the takeover screen.
7. `integrations` skill. **API keys done** (code tools, host binding, key card in chat, Connections panel). **MCP done** (approval and sign-in cards, the relay, `connect_mcp_server`, the `mcp` executor). **OAuth sign-in done** for the providers defined in code (`start_oauth`, token refresh, `access_token` in code tools). **Gmail and RSS builtins done** (`gmail_messages` on the Google sign-in, `rss_items`). Next: a confirmation step for tools with side effects, and reconnecting from the Connections page.

## Not now

- **Judge:** not being built yet. When it is, it runs only on request, never automatically after a layout edit.
