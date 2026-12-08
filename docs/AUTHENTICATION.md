# Authentication

How the Pi gets and stores credentials for third-party services: API keys, OAuth, and remote MCP servers. For where this code lives, see [BACKEND.md](BACKEND.md).

## Auth types

| Type            | How the user connects                                   | Examples                                                                    |
| --------------- | ------------------------------------------------------- | --------------------------------------------------------------------------- |
| None            | nothing                                                 | Open-Meteo weather                                                          |
| Secret URL      | paste a URL                                             | Google calendar private iCal address                                        |
| API key / token | paste a key in the web app                              | Todoist, Notion internal integration, Home Assistant, transit APIs          |
| OAuth           | click "Sign in", approve, done                          | Google (Calendar, Gmail, Tasks, Drive), Fitbit, Strava, GitHub              |
| MCP             | "connect my Notion" → sign in if the server requires it | remote MCP servers (Notion, GitHub, Linear, …)                              |

Prefer the simplest type that works.

## Secrets

- All credentials (API keys, secret URLs, OAuth access/refresh tokens, MCP client registrations) are stored in the secrets table, never in tool definitions, dashboard state or LLM prompts.
- Secrets belong to a [connection](#connections-and-health). The caller (the automation executor or the test endpoint) loads the secrets for a tool's connection and passes them into `run()`. Tools never read the secrets table themselves.
- The caller refreshes expired OAuth access tokens before passing them in.
- Secret values are scrubbed from tool errors and results before they reach state, a prompt or a log.

### Host binding

A connection lists the hosts its secrets may be sent to (`allowed_hosts`, e.g. `api.wmata.com`). This blocks a prompt-injected agent from building a tool that sends a key somewhere else.

- A code tool's `fetch` only fills in a secret for a request to one of those hosts, and only after checking the host. Redirects aren't followed. See [Code tools](BACKEND.md#code-tools).
- A tool that sends secrets must have at least one allowed host among its own when it is saved.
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
- **Providers that append** `?code=…&state=…` to a `redirect_uri` that already has a query put the first parameter inside `return_to`. The relay splits it back out; the address itself must still pass the check above.
- **A refused link** shows which parameter names arrived and where `return_to` pointed, never their values, so a provider's quirks can be diagnosed.
- **Use `location.replace`** so the code doesn't stay in browser history.
- **Only navigate to the Pi, never `fetch` it or frame it.** Chrome's Local Network Access prompt covers fetches, subresources and iframes from public sites, but not top-level navigation. Confirm this in current Chrome once the relay is deployed.
- **Verify `state`** on the Pi to block forged callbacks.
- **No third-party scripts.** `firebase.json` sets a strict CSP, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.

## PKCE

Used on every OAuth sign-in:

1. When a sign-in starts, the Pi generates a random `code_verifier` and keeps it.
2. The Pi sends only its hash (`code_challenge`) in the sign-in link.
3. When it exchanges the code, the Pi sends the original verifier, and the provider checks it against the hash.

## OAuth providers

**Built:** sign-in through the relay, token refresh, and code tools that send the access token. Not yet: Reconnect on the Connections page (the agent's `start_oauth` reconnects), health checks.

The project owns one OAuth app per provider (only Google so far). Each one registers the relay URL. Users never create their own OAuth credentials.

- **Providers are defined in code** (`auth/providers.py`), not SQLite: endpoints, the access the agent can ask for (by name, e.g. `calendar` → `calendar.readonly`, `calendar_edit` → `calendar.events`), the API hosts the token may go to, PKCE, and extra sign-in parameters. Adding one means registering an app first, so the agent can never add or change a provider.
- **Client ids and secrets are settings**, by provider id: `EINK_OAUTH_CLIENTS='{"google": {"client_id": "…", "client_secret": "…"}}'` in the Pi's `backend/.env`. A provider without one shows as unavailable to the agent.
- **One connection per provider** (type `oauth`, `provider` = its id), named after the account (`Google (me@gmail.com)`). Its `scopes` are what the provider says it granted, and its `allowed_hosts` are the provider's API hosts.
- **Tokens** are one secret, `oauth_tokens` (access token, refresh token, absolute expiry). Tools never see it: a tool on an `oauth` connection may only list the secret `access_token`, which the executor fills with a current token, refreshing it first (one refresh at a time per connection) if it expires within a minute.
- **Builtins on a sign-in** (`gmail_messages`) need no linking: the executor uses the provider's connection and checks that its scopes cover the builtin's access.
- **Asking for more access** signs in again with everything granted before plus the new scopes, and updates the same connection, so existing tools keep working.
- **Failures:** a refused refresh (`invalid_grant`) → `needs_reauth`. A 401 from the API → `needs_reauth`. A 403 doesn't: on these APIs it usually means a missing scope or an API that isn't enabled.

The flow (`start_oauth` in `agent/tools/oauth.py`, `auth/oauth.py`):

1. The agent calls `start_oauth(provider, access)`. If the connection already has that access, it returns at once.
2. The Pi builds the sign-in link: `redirect_uri` is the relay URL exactly, `state` carries the nonce and the web app's callback address, plus a PKCE challenge.
3. The chat shows a sign-in card. Provider → relay → the Pi's `/oauth/callback`, which hands the code to the waiting turn by `state` and closes the card.
4. The Pi exchanges the code (with the verifier and, where there is one, the client secret), reads the account name, and stores the tokens.

Rules for every provider:

- The client secret, where required, ships with every Pi (not committed to the repo), so PKCE is the real protection.
- Providers without PKCE (Strava, possibly others) rely on the shared secret alone.
- **Google:** Gmail scopes are "restricted." Until Google verifies the app, it stays in Testing mode. In Testing mode:
    - test users must be added by hand (max 100)
    - users see an "unverified app" warning
    - refresh tokens likely expire after ~7 days, so check Google's current rules

PKCE support per provider is from memory. Verify it in each provider's docs before building that integration.

## Remote MCP servers

Only remote (Streamable HTTP) servers are supported. No local stdio servers run on the Pi. **Built:** connecting, sign-in through the relay, saving tools, calling them from chats and automations, and token refresh. Not yet: the Connections page Reconnect for MCP, health checks, and periodic tool-list refresh.

A remote MCP server is used like a web API, not a live connection. Each call opens a connection, initializes, and calls (`tools/mcp.py`, on the official MCP Python SDK, pinned).

**Adding a server needs no new code.** One generic client handles every server:

- **The server is an `mcp` connection** with its `url` (`allowed_hosts` is its host). Its tokens (`mcp_tokens`) and client registration (`mcp_client`) are that connection's secrets.
- **Its tools** go in one namespace named after the server, kind `mcp`, with `config` `{remote_name, read_only}` (`read_only` from the server's `readOnlyHint`, for the planned confirmation step). Tool names are `<namespace>_<remote name>`, or the remote name alone when it already starts with the namespace (`lucid_search`). Schemas and descriptions come from the server.
- Tools and the namespace are journaled, so undo removes them. The connection isn't (like every connection), so connecting again needs no new approval.

The flow (`connect_mcp_server` in `agent/tools/mcp.py`, `services/mcp.py`):

1. User: _"Connect my Notion."_ The agent finds the server URL in the service's own docs, or uses one the user pastes. A curated list and MCP Registry search are not built.
2. The agent calls `connect_mcp_server(url)`. The URL must be `https://` (`http://` only on localhost), with no credentials. Agents never handle credentials.
3. **The user approves a new server first**, on an approval card ([Asking the user](AGENTS.md#asking-the-user)), before the Pi contacts it at all, since registering a client creates something on the server's side. The card is built from the URL, never from the model's words: "Connect to `host`?", the full URL, what approving does, and a "only connect servers you trust" warning. A server that already has a connection is reconnected without asking.
4. The Pi lists the server's tools. If the server answers 401, the SDK's OAuth client runs the MCP auth spec: discovery, Dynamic Client Registration with the relay as `redirect_uri` (`https://eink-4a12c.web.app/?return_to=<web app address>/oauth/callback`, from `EINK_OAUTH_RELAY_URL` and the address the web app sends with each message), and a PKCE sign-in.
5. **Sign-in:** the chat shows a sign-in card with a button that opens the provider's page in a new tab. The turn waits. The provider → relay → the Pi's `/oauth/callback`, which hands the code to the waiting sign-in by `state` and closes the card. The SDK exchanges the code (checking `state` and `iss`) and stores the tokens.
6. The Pi saves the tools and the agent tells the user what is now connected. Reconnecting the same URL adds, updates and removes tools to match the server, keeping removed ones an automation still uses.

Later calls (chats, automations, `test_tool`) run through the executor, which loads the stored tokens. The SDK refreshes an expired access token itself. The SDK only keeps two things in memory, so we store them with the tokens and restore them for each new client: the token's absolute expiry (without it an expired token gets a whole new sign-in instead of a refresh) and the discovered sign-in servers (`mcp_auth_servers`; without them a refresh guesses the token endpoint as `<server>/token`, which 404s on Lucid). If the server still refuses, there is no user to ask: the call fails and the connection becomes `needs_reauth`.

If the user later opens the web app at a different address, the stored registration's `redirect_uri` no longer matches, and the next sign-in registers a new client.

Caveats:

- Not every server supports automatic registration, and some only accept `localhost` redirect URLs (Vercel and Canva in our tests). Fall back to an API key if the service has one.
- A connect without the web app's address (no browser) can't sign in and returns `needs_sign_in`. The SDK may still have registered a client by then.
- MCP output (email bodies, page content) and tool descriptions are untrusted and may contain prompt injections aimed at the agents.

## Integrations

Starting list. Auth details are from memory, so verify before building.

| Integration                     | Auth                                 | PKCE        | Dashboard use                               |
| ------------------------------- | ------------------------------------ | ----------- | ------------------------------------------- |
| Weather (Open-Meteo)            | none                                 | n/a         | Forecast                                    |
| Calendar via iCal URL           | secret URL                           | n/a         | Read-only calendar, no OAuth                |
| Google Calendar / Gmail / Tasks | OAuth                                | ✅          | Events, unread count, email summary, to-dos |
| Fitbit                          | OAuth                                | ✅ (verify) | Sleep, steps                                |
| Strava                          | OAuth                                | ❌ (verify) | Weekly mileage, last activity               |
| GitHub                          | OAuth or MCP                         | verify      | Notifications, PRs                          |
| Todoist                         | API token                            | n/a         | Task list                                   |
| Notion                          | integration token or MCP             | n/a         | Habits/to-do database                       |
| Home Assistant                  | long-lived token (or its MCP server) | n/a         | Sensors, who's home                         |
| Transit (GTFS-realtime)         | usually an API key                   | n/a         | Next train/bus                              |
