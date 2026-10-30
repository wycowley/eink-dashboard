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

Prefer the simplest type that works. API keys and iCal URLs get integrations onto the display before OAuth exists.

## Secrets

- All credentials (API keys, secret URLs, OAuth access/refresh tokens, MCP client registrations) are stored in the secrets table, never in tool definitions, dashboard state or LLM prompts.
- Secrets belong to a [connection](#connections-and-health). The caller (the automation executor or the test endpoint) loads the secrets for a tool's connection and passes them into `run()`. Tools never read the secrets table themselves.
- The caller refreshes expired OAuth access tokens before passing them in.

## Connections and health

Credentials expire or get revoked: refresh tokens die (Google Testing mode, roughly every 7 days), users revoke access, API keys get rotated, MCP servers change. Users must find out quickly and fix it with one click, without anything else breaking.

### Connection is a first-class entity

Every set of credentials belongs to a **connection**: one Google account, one Notion MCP server, one Todoist key. Tools reference a `connection_id`, never raw secrets. Each connection tracks:

- type (API key, OAuth, MCP), provider, display name, scopes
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
- **On the e-ink display itself:** connection health is written to dashboard state under a system key (e.g. `system.connections`). The user may rarely open the web app, so screens can show a small "Reconnect Google in the app" notice. This uses the same conditional-notification mechanism as any other state.
- **Agents can see connection status.** If a user asks for a Gmail automation while Google needs re-auth, the agent points them to Reconnect first.

### API

- `GET /api/connections`: list with status
- `POST /api/connections/{id}/reconnect`: returns a sign-in URL (OAuth/MCP), or accepts a new key
- `POST /api/connections/{id}/check`: run the health check now
- `DELETE /api/connections/{id}`

## OAuth relay

OAuth providers redirect to a fixed, registered URL, but the Pi is only reachable on the home network. A static relay page hosted on GitHub Pages is the registered `redirect_uri` for every provider. Its only job is to send the browser back to the Pi.

```
LAN web app ──▶ provider consent page
                (redirect_uri = https://<user>.github.io/<relay>/,
                 state = {nonce, return_to: "http://<pi>.local/oauth/callback"})
            ──▶ relay page (static JS): validate return_to, location.replace(return_to + ?code&state)
            ──▶ Pi backend: verify nonce, exchange code (+ PKCE verifier) for tokens, store as secrets
```

This works because every hop is a browser redirect, and the user's browser can reach the Pi.

Rules:

- **The relay never exchanges codes or sees tokens.** It only forwards the browser.
- **No open redirect.** The relay only forwards to private-network targets: `*.local`, `10.*`, `172.16–31.*`, `192.168.*`.
- **Use `location.replace`** so the code doesn't stay in browser history.
- **Verify the `state` nonce** on the Pi to block forged callbacks.
- **Test it in current Chrome early.** Chrome is tightening how public sites can reach local-network addresses. Full-page navigations should be unaffected, but confirm it.

The relay is a separate static site and is deployed independently of the Pi.

## PKCE

PKCE (Proof Key for Code Exchange) is used on every OAuth sign-in. It's automatic and needs nothing from the user:

1. When a sign-in starts, the Pi generates a random `code_verifier` and keeps it.
2. The Pi sends only its hash (`code_challenge`) in the sign-in link.
3. When it exchanges the code, the Pi sends the original verifier, and the provider checks it against the hash.

A code intercepted in transit (through the relay, browser history or logs) is useless without the verifier.

## OAuth apps

The project owns one OAuth app per provider (Google, Microsoft, Spotify, …). Each one registers the relay URL. Users never create their own OAuth credentials.

- The client ID is public. The client secret, where a provider requires one, ships with the code on every Pi, so it isn't truly secret (although its not committed to the repository). PKCE is what actually protects the flow.
- For providers without PKCE support (Strava, possibly others), the shared secret is the only protection. The risk is that someone could pretend to be the app. They still couldn't get anyone's tokens.
- **Google:** Gmail scopes are "restricted." Until Google verifies the app, it stays in Testing mode. In Testing mode:
    - test users must be added by hand (max 100)
    - users see an "unverified app" warning
    - refresh tokens likely expire after ~7 days, so check Google's current rules

    This is acceptable for the project and a known limitation for real use.

PKCE support per provider is from memory. Verify it in each provider's docs before building that integration.

## Remote MCP servers

Only remote (Streamable HTTP) servers are supported. No local stdio servers run on the Pi.

**Model:** a remote MCP server is used like a web API, not a live connection.

- **Connecting:** `initialize` → `list_tools`. Store the tool list in SQLite, so agents and tool search never need a live connection.
- **Calling a tool:** initialize again if needed, then `call_tool`. If an old session has expired, re-initialize.
- **Refreshing the tool list:** periodically, or when the user asks.

**Adding a server needs no new code.** One generic client handles every server, and each server is a database row (name, URL, auth details). The flow:

1. User: _"Connect my Notion."_
2. The agent finds the server URL: from a small curated list shipped with the app, by searching the official MCP Registry, or from a URL the user pastes.
3. The agent calls the backend's `connect_mcp_server(url)` action. Agents never handle credentials.
4. If the server requires sign-in, the backend follows the MCP auth spec:
    - discovers the server's sign-in endpoints
    - registers itself as an OAuth client automatically (Dynamic Client Registration), with the relay as its `redirect_uri`
    - starts a PKCE sign-in and returns a link for the web app to open

    Check whether the MCP Python SDK's OAuth client helper covers this before writing it from scratch.

5. The user approves → relay → Pi. The Pi stores tokens and its client registration as secrets, saves the tool list, and shows the user the new tools.

With automatic registration, the project doesn't need its own OAuth app per MCP server. Caveats:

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
