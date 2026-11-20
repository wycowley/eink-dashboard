# Authentication

How the Pi gets and stores credentials for third-party services: API keys, OAuth, and remote MCP servers. For where this code lives, see [BACKEND.md](BACKEND.md).

## Auth types

| Type            | How the user connects                                   | Examples                                                                    |
| --------------- | ------------------------------------------------------- | --------------------------------------------------------------------------- |
| None            | nothing                                                 | Open-Meteo weather                                                          |
| Secret URL      | paste a URL                                             | Google/Outlook calendar private iCal address                                |
| API key / token | paste a key in the web app                              | Todoist, Notion internal integration, Home Assistant, transit APIs          |
| OAuth           | click "Sign in", approve, done                          | Google (Calendar, Gmail, Tasks), Microsoft, Spotify, Fitbit, Strava, GitHub |
| MCP             | "connect my Notion" → sign in if the server requires it | remote MCP servers (Notion, GitHub, Linear, …)                              |

Prefer the simplest type that works.

## Secrets

- All credentials (API keys, secret URLs, OAuth access/refresh tokens, MCP client registrations) are stored in the secrets table, never in tool definitions, dashboard state or LLM prompts.
- Secrets belong to a [connection](#connections-and-health). The caller (the automation executor or the test endpoint) loads the secrets for a tool's connection and passes them into `run()`. Tools never read the secrets table themselves.
- The caller refreshes expired OAuth access tokens before passing them in.
- Secret values are scrubbed from tool errors and results before they reach state, a prompt or a log.

### Host binding

A connection lists the hosts its secrets may be sent to (`allowed_hosts`, e.g. `api.wmata.com`). This blocks a prompt-injected agent from building a tool that sends a key somewhere else.

- The `http` executor refuses to fill `{secret:…}` into a request whose final URL host isn't allowed. Redirects aren't followed.
- A tool that sends secrets can't have placeholders in its URL's host, and its host must already be allowed when it is saved.
- Hosts are only added when the user approves them: they are shown on the key card in chat and added when the user saves. The agent can't add hosts any other way.
- Builtin tools are trusted code and aren't host-bound.

### Entering an API key

1. The agent calls `request_api_key` (service, secret name, hosts, plain-language steps, sign-up link). The backend creates or reuses the provider's connection.
2. The chat shows a secure card. The turn waits (15 minutes at most) for the user.
3. The web app posts the value to `POST /api/threads/{id}/requests/{request_id}`. It goes straight to the secrets table and the hosts are approved. The model only sees `saved`, `approved`, `cancelled`, `timed_out` or `already_set`.
4. If a stored key is rejected (401/403), the connection becomes `needs_reauth` and the agent asks again with a "Replace your key" card.

Keys can also be replaced or removed on the Connections panel of the home page.

## Connections and health

### Connection is a first-class entity

Every set of credentials belongs to a **connection**: one Google account, one Notion MCP server, one Todoist key. Tools reference a `connection_id`, never raw secrets. Each connection tracks:

- type (API key, OAuth, MCP), provider, display name, scopes, allowed hosts
- `status`: `connected` | `expiring` | `needs_reauth` | `error`
- `last_ok_at`, `last_error`, `expires_at` (when known)

### Detecting problems

- **Token refresh fails** (e.g. `invalid_grant`) → `needs_reauth`.
- **401/403 from an API or MCP server** after a refresh attempt → `needs_reauth`.
- **Known expiry approaching** (e.g. a refresh token within a day of its Google Testing-mode limit) → `expiring`, so the user can reconnect before anything breaks.
- **Health check:** a cheap periodic call per connection, such as MCP `initialize` or a provider's user-info endpoint. It catches problems even when no automation has run recently.
- **Other failures** (network, 5xx) → `error`. These are transient and retried. They don't ask the user to sign in again.

### What happens when a connection breaks

- Automations that depend on it are marked **blocked**, not failed. They stop retrying until the connection is fixed, then resume automatically.
- Dashboard state keeps its last good values, marked stale, so the display doesn't go blank.
- **Reconnecting reuses the same `connection_id`.** It re-runs the same sign-in flow (OAuth through the relay, or MCP sign-in) and updates the secrets in place. Tools and automations need no changes.

### Surfacing it to the user

- **Connections page in the web app:** every connection with a status badge, last success time, which automations and screens depend on it, and Reconnect / Remove buttons.
- **Global indicator:** a banner or nav badge on every page when any connection is `needs_reauth` or `expiring`.
- **In context:** tools, automations and screen previews show a warning when a connection they depend on is unhealthy.
- **On the e-ink display:** connection health is written to state (`system.connections`), so screens can show a "Reconnect Google" notice.
- **Agents can see connection status.** If a user asks for a Gmail automation while Google needs re-auth, the agent points them to Reconnect first.

### API

- `GET /api/connections`: list with status
- `POST /api/connections/{id}/reconnect`: returns a sign-in URL (OAuth/MCP), or accepts a new key
- `POST /api/connections/{id}/check`: run the health check now
- `DELETE /api/connections/{id}`

## OAuth relay

A static relay page on Firebase Hosting ([`relay/`](../relay/)) is the registered `redirect_uri` for every provider. It only sends the browser back to the Pi.

```
LAN web app ──▶ provider consent page (redirect_uri = https://<project>.web.app/…)
            ──▶ relay page (static JS): validate return_to, location.replace(return_to + ?code&state&iss)
            ──▶ Pi backend: verify state, exchange code (+ PKCE verifier) for tokens, store as secrets
```

The relay finds the Pi's callback (`return_to`) in one of two places:

- **`?return_to=` on the relay URL**, for MCP servers. Each Pi registers its own client, so its callback is part of the registered `redirect_uri` (`https://<project>.web.app/?return_to=http%3A%2F%2Feink.local%2Foauth%2Fcallback`). The MCP SDK's own `state` stays untouched. If the user later opens the web app at a different address, the Pi registers again.
- **`state`**, for our own OAuth apps (Google, …), whose `redirect_uri` is the same for every Pi. `state` is base64url JSON `{"n": nonce, "r": return_to}`.

`return_to` is built from the address the user opened the web app at when sign-in started.

Rules:

- **The relay never exchanges codes or sees tokens.** It only forwards the browser, with `code`, `state`, `iss` and `error*` and nothing else.
- **No open redirect.** `return_to` must be `http(s)://<host>[:port]/oauth/callback` exactly (no query, fragment or credentials), where the host is `*.local`, `10.*`, `172.16–31.*`, `192.168.*`, or loopback for development. Anything else shows an error page and the code is dropped.
- **Use `location.replace`** so the code doesn't stay in browser history.
- **Only navigate to the Pi, never `fetch` it or frame it.** Chrome's Local Network Access prompt covers fetches, subresources and iframes from public sites, but not top-level navigation. Confirm this in current Chrome once the relay is deployed.
- **Verify `state`** on the Pi to block forged callbacks.
- **No third-party scripts.** `firebase.json` sets a strict CSP, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.

## PKCE

Used on every OAuth sign-in:

1. When a sign-in starts, the Pi generates a random `code_verifier` and keeps it.
2. The Pi sends only its hash (`code_challenge`) in the sign-in link.
3. When it exchanges the code, the Pi sends the original verifier, and the provider checks it against the hash.

## OAuth apps

The project owns one OAuth app per provider (Google, Microsoft, Spotify, …). Each one registers the relay URL. Users never create their own OAuth credentials.

- The client secret, where required, ships with every Pi (not committed to the repo), so PKCE is the real protection.
- Providers without PKCE (Strava, possibly others) rely on the shared secret alone.
- **Google:** Gmail scopes are "restricted." Until Google verifies the app, it stays in Testing mode. In Testing mode:
    - test users must be added by hand (max 100)
    - users see an "unverified app" warning
    - refresh tokens likely expire after ~7 days, so check Google's current rules

PKCE support per provider is from memory. Verify it in each provider's docs before building that integration.

## Remote MCP servers

Only remote (Streamable HTTP) servers are supported. No local stdio servers run on the Pi.

A remote MCP server is used like a web API, not a live connection.

- **Connecting:** `initialize` → `list_tools`. Store the tool list in SQLite, so agents and tool search never need a live connection.
- **Calling a tool:** initialize again if needed, then `call_tool`. If an old session has expired, re-initialize.
- **Refreshing the tool list:** periodically, or when the user asks.

**Adding a server needs no new code.** One generic client handles every server, and each server is a database row (name, URL, auth details). The flow:

1. User: _"Connect my Notion."_
2. The agent finds the server URL: from a small curated list shipped with the app, by searching the official MCP Registry, or from a URL the user pastes.
3. The agent calls the backend's `connect_mcp_server(url)` action. Agents never handle credentials.
4. **The user approves the server first**, on an approval card in the chat ([Asking the user](AGENTS.md#asking-the-user)), before the Pi contacts it at all, since registering a client creates something on the server's side. The backend fills the card from what it checked itself, never from the model's words: the server's name and host, where the URL came from (curated list, MCP Registry, or pasted, with a "check you trust this" warning for pasted URLs), and that its tools become available to the agent and automations. A declined server isn't asked about again in the same turn.
5. If the server requires sign-in, the backend follows the MCP auth spec:
    - discovers the server's sign-in endpoints
    - registers itself as an OAuth client automatically (Dynamic Client Registration), with the relay as its `redirect_uri`
    - starts a PKCE sign-in and returns a link for the web app to open

    Check whether the MCP Python SDK's OAuth client helper covers this before writing it from scratch.

6. The user signs in → relay → Pi. The Pi stores tokens and its client registration as secrets, saves the tool list, and shows the user the new tools.

Caveats:

- Not every server supports automatic registration. Fall back to a pasted API key, or a hand-configured entry in the curated list.
- Some servers may only accept `localhost` redirect URLs. Test the relay against Notion and one or two others early.
- MCP output (email bodies, page content) is untrusted and may contain prompt injections aimed at the agents.

## Integrations

Starting list. Auth details are from memory, so verify before building.

| Integration                     | Auth                                 | PKCE        | Dashboard use                               |
| ------------------------------- | ------------------------------------ | ----------- | ------------------------------------------- |
| Weather (Open-Meteo)            | none                                 | n/a         | Forecast                                    |
| Calendar via iCal URL           | secret URL                           | n/a         | Read-only calendar, no OAuth                |
| Google Calendar / Gmail / Tasks | OAuth                                | ✅          | Events, unread count, email summary, to-dos |
| Microsoft (Outlook, To Do)      | OAuth                                | ✅          | Same, for school/work accounts              |
| Spotify                         | OAuth                                | ✅          | Now playing, recently played                |
| Fitbit                          | OAuth                                | ✅ (verify) | Sleep, steps                                |
| Strava                          | OAuth                                | ❌ (verify) | Weekly mileage, last activity               |
| GitHub                          | OAuth or MCP                         | verify      | Notifications, PRs                          |
| Todoist                         | API token                            | n/a         | Task list                                   |
| Notion                          | integration token or MCP             | n/a         | Habits/to-do database                       |
| Home Assistant                  | long-lived token (or its MCP server) | n/a         | Sensors, who's home                         |
| Transit (GTFS-realtime)         | usually an API key                   | n/a         | Next train/bus                              |
