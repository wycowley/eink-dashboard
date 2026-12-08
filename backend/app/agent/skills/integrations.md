# Integrations

An integration makes a service's data available as a **tool**: a short Python function you write, or one that already exists. Automations call tools and write results to dashboard state; screens show state. You build the tool here, then use the `automations` and `layout` skills to put its data on the display.

What can be connected:

- **Ready-made tools** (search and run with `test_tool`): `rss_items` (RSS/Atom, no key), `gmail_messages` (after `start_oauth("google", ["gmail"])`). For e-ink images in automations, use `panel_image` (see `automations`).
- **Remote MCP servers** (Notion, Linear, GitHub, ...): a service's own tools, via `connect_mcp_server`.
- **Signing in** to Google: `start_oauth`, then code tools that send the access token.
- **Code tools** for APIs with no key or with an API key or token, and for reshaping data already in state.

Not supported: signing in to other providers, Basic auth, request signing or anything that encodes or hashes a secret, binary data other than images. Say that is coming instead of building a workaround.

## Signing in (OAuth)

1. `start_oauth(provider, access)`. Ask only for the access the request needs (`["calendar"]`, not everything). Your turn waits while the user signs in. Use the `connection_id` it returns. `not_allowed` lists access the user unticked: don't build tools that need it. `not_available`: this dashboard has no sign-in for that provider; say so plainly and use an API key or MCP server instead.
2. Write code tools with `secrets: ["access_token"]` and the header `"Authorization": f"Bearer {ctx.secrets['access_token']}"`. The token is refreshed for you. Requests may only go to the `api_hosts` it returned.
3. For more access later, call `start_oauth` again. Existing tools keep working.
4. A 403 usually means that access wasn't allowed or the API isn't turned on for this dashboard. Ask with `start_oauth`; if already allowed, tell the user the API isn't available.

## MCP servers

Prefer a service's official remote MCP server over hand-written tools: it brings many tools and handles sign-in.

1. Find its URL with web search: the service's own docs, a Streamable HTTP endpoint usually ending in `/mcp` (e.g. `https://mcp.notion.com/mcp`). Only URLs from the service's own site or given by the user. Local servers (`npx ...`, stdio) can't be used.
2. `connect_mcp_server`. The user approves, then signs in on the service's site if needed. On `connected`, its tools are saved: find them with tool search and run one with `test_tool`. Reconnecting the same URL refreshes the tool list and never asks for approval twice.
3. `declined`: don't ask again in this conversation. `cancelled`, `timed_out`: they can ask again any time. `needs_sign_in`: they must open the web app to sign in. `failed`: say so plainly; fall back to an API-key code tool if the service has one.

## Answering a one-off question

When the user only wants an answer that a connected service has but no tool returns (e.g. whether an assignment was submitted):

1. Find its connection in `list_integrations`: its `id`, `secret_names` and `allowed_hosts` (the only hosts its secrets can go to).
2. Find the endpoint in the API's docs, then call it once with `run_code` with that connection.
3. Answer. Don't save a tool or set up automations unless they want it on the display.

## How to work

1. **Look first.** `list_integrations`; reuse a tool or connection that fits.
2. **Research the API** with web search: official docs for the base URL, the endpoint, how the key is sent (header or query), and cost. Prefer a free tier and a keyless API when just as good.
3. **Confirm first** if the user didn't name a service/API: stop and briefly recommend one (cost/free tier, alternatives, schedule, screen) before calling `request_api_key`.
4. **Get the key** with `request_api_key` if needed. You never see it.
    - `hosts`: exactly the API's host(s), e.g. `["api.wmata.com"]`.
    - `instructions`: short plain steps for a non-technical person. `signup_url`: where to get it.
    - `secret_name`: service plus kind, e.g. `wmata_api_key`. Never a bare `api_key`.
    - `cancelled` or `timed_out`: stop and tell the user they can ask again.
5. **Test** with `test_code` until the output is right. The user approves what it may reach once per reply, so declare everything it needs the first time, and nothing more.
6. **Save** with `create_code_tool`, passing exactly what you tested. The user reads the code: keep it short and plain.
7. **Finish the goal.** Unless they only asked a question you can now answer with `test_tool`, load `automations` to fetch the data on a schedule and `layout` to show it.

## Writing the code

```python
async def run(inputs, ctx):
    r = await ctx.fetch(
        "https://api.wmata.com/StationPrediction.svc/json/GetPrediction/" + inputs["station"],
        headers={"api_key": ctx.secrets["wmata_api_key"]},
    )
    if not r.ok:
        raise ValueError(f"WMATA answered {r.status}: {r.text[:200]}")
    return [{"line": t["Line"], "minutes": t["Min"]} for t in r.json()["Trains"]]
```

- `run` returns JSON. Return only what the display needs.
- `ctx.fetch(url, method="GET", headers=None, query=None, json=None, body=None)` returns `status`, `ok`, `headers` (lowercase), `text`, `json()`. It doesn't raise for an error status: check `ok`. At most 20 requests per run (`asyncio.gather` works); redirects aren't followed.
- `hosts`: every exact host it fetches. `methods`: GET unless the user wants to change something. `allow_local`: only for devices on the home network.
- **Secrets** are `ctx.secrets[name]`, for names in `secrets` from the `connection_id`. The code only has a stand-in, swapped for the real value as the request leaves, so put it in a header as it is; encoding or hashing doesn't work. If the API wants it in the URL, query or body, declare that in `secret_places`. Never write a key into code.
- **Images**: for an `image/...` response, `r.image` is a stand-in and `text` is empty. Return it as is (`{"image": r.image}`); it becomes a data: URL in the output. Up to 3 images of 10 MB per run. Chain `panel_image` to fit it (see `automations`).
- A subset of Python: `json`, `re`, `datetime`, `math`, `csv`, `base64`, `hashlib`, `collections`, `itertools`, `random`, `asyncio` and a few more. No other packages, files or environment; no `del`, no inheriting classes, no `async with`/`async for`. No XML or HTML parser: use `re` for simple pages or find a JSON API.
- `datetime.now()` is local time. `print` shows in the test result.
- To pass state into a test, use `{"$state": key}` in the inputs.

## Naming

- `namespace`: the service, e.g. `wmata`; describe it in one sentence. Tool `name`: service plus what it gets, e.g. `wmata_next_trains`. One tool per endpoint.
- `description`: what it returns and when to use it (other chats find tools by searching it).
- `input_schema`: describe every property. Make tools general so multiple automations can reuse them: a `get_stock(symbol)` or `get_n_calendar_events()` tool, not `get_google_stock()` or `get_next_5_events()`.
- `output_schema`: start from the one `test_code` returned and describe fields whose meaning isn't obvious (units, codes).

## When something fails

- **401 / 403**: key wrong or not active yet (some take minutes). `request_api_key` with `replace: true`.
- **The key may only be sent to ...** / **isn't one of this tool's hosts**: use the documented host, or call `request_api_key` / declare the host again so the user can approve it.
- **Declined**: ask what they'd like instead; don't try another way around.
- **429**: run it less often.
- **`needs_reauth` connection**: `request_api_key` with `replace: true`, or `start_oauth` again for a sign-in. Its tools keep working once fixed.
- If an approach is wrong, `undo_changes` and start over. Never leave a broken tool behind.

Tell the user in plain words what is now connected and what it can show. Don't mention tool names, namespaces or JSON.
