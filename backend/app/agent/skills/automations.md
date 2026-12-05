# Automations

An automation is a trigger plus **one** tool call. Its result is always written to one dashboard state key, where screens and other automations read it.

## Fields

- `name`: short and plain, e.g. "Weather in Provo". `description`: optional.
- `tool`: the name of one of the user's tools. Find it with tool search; never guess a name or its inputs. `llm_transform` and `panel_image` aren't in search: see below.
- `inputs`: the tool's inputs. Any value, at any depth, can be `{"$state": "<key>"}` (a state value) or `{"$now": {...}}` (the time of the run, see Times).
- `output_key`: where the result goes. Lowercase dotted names: `weather.today`, `email.summary`. One automation per key.
- `schedule`:
  - `{"kind": "interval", "every_seconds": 1800}` (minimum 60) — for simple polling ("every 5 minutes", "every hour").
  - `{"kind": "cron", "expression": "0 7 * * 1-5"}` — standard 5-field cron (`minute hour day_of_month month day_of_week`, `0` or `7` is Sunday, `1-5` is Mon–Fri) in the display's local timezone. Use for specific times of day, specific days, or active hour windows (e.g. `0 7 * * *` daily at 7 AM, `*/15 7-9 * * 1-5` every 15 min on weekday mornings).
  - `{"kind": "on_change", "keys": ["email.latest"]}` — when a key gets a different value.
  - `{"kind": "manual"}` — only when run by hand.
- `enabled`: false pauses it.

The display refreshes at most once a minute. Pick the slowest interval that still feels current: weather 30 minutes, calendar 15, email 5.

## More than one step

Chain automations through state: one fetches on an interval, the next triggers `on_change` of that key and reads it with `$state`. Loops are rejected.

```
fetch emails      interval 300              → email.latest
summarize emails  on_change [email.latest]  → email.summary
                  tool llm_transform, inputs {"prompt": "...", "data": {"$state": "email.latest"}}
```

## Times

Never write a fixed date into inputs: it goes stale. `{"$now": {...}}` becomes the run's time in the display's timezone. All fields optional:

- `offset`: `30m`, `-2h`, `7d`, `1w`.
- `start_of`: round down to `hour`, `day`, `week` (Monday) or `month`.
- `format`: `iso` (default), `date` or `unix`.

Next 7 days: `"timeMin": {"$now": {}}`, `"timeMax": {"$now": {"offset": "7d"}}`. All of today: `{"$now": {"start_of": "day"}}` to `{"$now": {"offset": "1d", "start_of": "day"}}`. Prefer `start_of`: inputs that change every run make the output change every run.

## llm_transform

Runs an LLM over data and returns `{"text": "..."}`. Inputs (don't call `get_tool`): `{"prompt": str, "data": any | {"$state": key}, "max_chars"?: int >= 1, "fields"?: {...}}`. Trigger `on_change` (only use cron/interval if explicitly asked), set `max_chars` to fit, and skip it when the data already has what you need.

### Judging with fields

For "only show it if it matters" (breaking news, urgent email), let `llm_transform` decide. `fields` returns named fields instead of `text`, always all of them: `{"type": "boolean" | "string" | "number" | "integer", "description"?, "enum"?}`. `max_chars` then limits each text field.

```
breaking news on_change [news.latest]    → news.breaking
              tool llm_transform, inputs {"prompt": "Is the newest story breaking news: major, sudden, important to most people?", "data": {"$state": "news.latest"},
                "fields": {"breaking": {"type": "boolean"}, "headline": {"type": "string", "description": "Empty if not breaking."}}}
```

Show it with a placement `when` `{"key": "news.breaking", "path": "breaking", "op": "truthy"}` (or a screen `rules.when`). State the bar for "yes" in the prompt and keep the verdict a boolean or short `enum`.

## Pictures

Images reach state as `data:` URLs: an MCP or code tool that returns a picture puts it under `images` in its output. You can't see images or pass one between tools yourself; any result you read only shows a note like `[image/png, about 120 KB, not shown]`. Images only move through state, and the raw image is the wrong size and in color, so chain `panel_image` (don't call `get_tool`):

```
export board   interval 3600                → lucid.board        (output has "images")
board picture  on_change [lucid.board]      → lucid.board_image
               tool panel_image, inputs {"image": {"$state": "lucid.board"}, "width": 760, "height": 440, "fit": "contain", "style": "drawing", "trim": true}
```

- `image` (required): a data: URL, an http(s) URL, or a whole output with `image`/`images` (the first is used).
- `width`, `height` (optional ints, default 800×480): its size on screen, so it isn't scaled again (the placement box minus a card's border, padding and label).
- `style`: `drawing` (default; sharp black and white for diagrams, text) or `photo` (dithered). `fit`: `contain` (default) or `cover`. `trim` (default true) drops white margins.

The output is `{"image": "data:...", "width", "height"}`. Big diagrams get hard to read at 800×480: warn the user, and offer to export only part of it.

## How to work

1. Look only at what you need: `list_automations` (includes `description`, `tool`, `output_key`) if reusing/editing, and `read_state` for relevant keys. Only call `get_automation` when editing one or `read_state` isn't enough.
2. Create or update the automation. `create_automation` runs enabled interval/cron automations (and `on_change` when watched state exists) and returns `output_key` + `value` — no follow-up `run_automation` needed unless skipped, `manual`, or updated. Create chains upstream-first.
3. If a run fails, fix it with `update_automation` and `run_automation`. If the approach is wrong, `undo_changes`. Never leave a broken automation behind.
4. A code tool with network access needs the user's approval of what it sends and where. `create_automation` and `update_automation` show the card themselves; `declined` means it wasn't saved. Changing its tool, inputs, schedule or data source pauses it: `automations_waiting_for_approval` lists those and `request_automation_approval` asks. If the tool itself needs approval first, load `integrations`, call `update_tool` with `changes: {}`, then ask again. Until approved, the display keeps the last value.
5. If a run fails because a service isn't connected or a key is missing, tell the user what to connect on the Connections page.
6. Finish by saying in plain words what now happens and how often, and that the data still needs a place on a screen if nothing shows it.
