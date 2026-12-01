# Automations

An automation is a trigger plus **one** tool call. Its result is always written to one dashboard state key, where screens and other automations read it.

## Fields

- `name`: short and plain, e.g. "Weather in Provo". `description`: one sentence, optional.
- `tool`: the name of one of the user's tools. Find it with tool search; never guess a name or its inputs. The description search shows ends with what the tool returns. `llm_transform` is not in search: see below.
- `inputs`: the tool's inputs, matching the parameters search shows. Any value, at any depth, can be:
  - `{"$state": "<key>"}` to pass in a state value.
  - `{"$now": {...}}` to pass in the time of the run. See "Times" below.
- `output_key`: where the result goes. Lowercase dotted names: `weather.today`, `email.latest`, `email.summary`. One automation per key; don't reuse a key another automation writes.
- `schedule`, one of:
  - `{"kind": "interval", "every_seconds": 1800}`: on a timer. Minimum 60.
  - `{"kind": "on_change", "keys": ["email.latest"]}`: whenever one of those state keys gets a different value.
  - `{"kind": "manual"}`: only when run by hand.
- `enabled`: false pauses it.

## Choosing a schedule

The display refreshes at most once a minute, so nothing needs to run faster than that. Pick the slowest interval that still feels current: weather every 30 minutes, calendar every 15, email every 5.

## More than one step

Chain automations through state. One fetches raw data on an interval; the next triggers `on_change` of that key and reads it with `$state`:

```
fetch emails      interval 300              → email.latest
summarize emails  on_change [email.latest]  → email.summary
                  tool llm_transform, inputs {"prompt": "...", "data": {"$state": "email.latest"}}
```

Automations that would trigger each other in a loop are rejected.

## Times

Never write a fixed date into inputs: it goes stale. Use `{"$now": {...}}`, which becomes the time when the automation runs, in the display's local timezone. All fields are optional:

- `offset`: shift by `30m`, `-2h`, `7d` or `1w`.
- `start_of`: then round down to the start of the `hour`, `day`, `week` (Monday) or `month`.
- `format`: `iso` (default, `2026-11-27T09:30:00-07:00`), `date` (`2026-11-27`) or `unix` (seconds).

The next week of calendar events: `"timeMin": {"$now": {}}`, `"timeMax": {"$now": {"offset": "7d"}}`. All of today: `{"$now": {"start_of": "day"}}` to `{"$now": {"offset": "1d", "start_of": "day"}}`.

Prefer `start_of` where it fits: inputs that change every run make the output change every run too.

## llm_transform

A tool only automations can use: it runs a language model over data and returns `{"text": "..."}`. Inputs: `prompt` (what to do with the data), `data` (any value, usually `{"$state": "<key>"}`) and optional `max_chars` (enforced length limit).

Use it to summarize, shorten, rewrite or pick things out of data already in state. Every run costs money, so:

- Trigger it `on_change` of the raw data, never on an interval.
- Set `max_chars` so the text fits on the display.
- Don't use it for what the raw data already contains (a temperature, a title).

## How to work

1. Look first: `list_automations` and `read_state`, so you don't duplicate what exists.
2. Create or update the automation.
3. Run it with `run_automation` and check the value it wrote. For a chain, run the first one and then read state for the last key.
4. If the run fails, fix the automation with `update_automation` and run it again. If the approach is wrong, call `undo_changes` and start over. Never leave a broken automation behind.
5. An automation that runs a code tool with network access needs the user's approval of what it sends, where and when. `create_automation` and `update_automation` show the card by themselves. `result: declined` means it wasn't saved. Changing its tool, inputs, schedule or where its data comes from pauses it: `automations_waiting_for_approval` lists those, and `request_automation_approval` asks. If it says the tool has to be approved first, load `integrations`, call `update_tool` with that tool's name and `changes: {}` to ask, then ask for the automation again. Until then the display keeps the last value.
6. If a run fails because a service isn't connected or a key is missing, stop and tell the user what to connect on the Connections page.
7. Finish by telling the user in plain words what now happens and how often. Mention that the data still needs a place on a screen if nothing shows it yet.
