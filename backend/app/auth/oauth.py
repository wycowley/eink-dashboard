"""OAuth sign-in and token refresh for the providers in `providers.py`.

Every provider's redirect_uri is the relay itself. The web app's address travels in
`state` (base64url JSON `{"n": nonce, "r": return_to}`), and the relay sends the browser
back there. The tokens are one `oauth_tokens` secret on the provider's connection; tools
get only the current access token, as the secret `access_token`.
"""

import asyncio
import base64
import hashlib
import json
import secrets as random
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx2

from app.db import connections, secrets
from app.db.database import Database
from app.models import Connection, ConnectionCreate

from .mcp import CALLBACK_PATH
from .providers import OAuthProvider

TOKENS = "oauth_tokens"
ACCESS_TOKEN = "access_token"
TIMEOUT_SECONDS = 20.0
# Refresh this long before the provider's expiry.
EXPIRY_MARGIN_SECONDS = 60


class OAuthError(Exception):
    """The provider refused a code exchange or refresh, or answered with nonsense."""


class ReauthNeeded(Exception):
    """The stored sign-in can't be refreshed: the user has to sign in again."""


class NotConfigured(Exception):
    """This dashboard has no client id for the provider."""


@dataclass(frozen=True)
class PendingSignIn:
    provider: OAuthProvider
    state: str
    url: str
    redirect_uri: str
    verifier: str | None
    scopes: list[str]


def _http() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def start(
    provider: OAuthProvider,
    scopes: list[str],
    *,
    relay_url: str,
    origin: str,
    granted: list[str] = (),
) -> PendingSignIn:
    """The provider's sign-in link. Asks again for what was `granted` before, so adding
    access never drops any."""
    client = provider.client()
    if client is None:
        raise NotConfigured(provider.id)
    wanted = list(dict.fromkeys([*provider.base_scopes, *granted, *scopes]))
    return_to = origin.rstrip("/") + CALLBACK_PATH
    state = _b64(json.dumps({"n": random.token_urlsafe(24), "r": return_to}).encode())
    params = {
        "response_type": "code",
        "client_id": client.client_id,
        "redirect_uri": relay_url,
        "scope": " ".join(wanted),
        "state": state,
        **provider.authorize_params,
    }
    verifier = None
    if provider.pkce:
        verifier = random.token_urlsafe(64)
        params["code_challenge"] = _b64(hashlib.sha256(verifier.encode()).digest())
        params["code_challenge_method"] = "S256"
    return PendingSignIn(
        provider=provider,
        state=state,
        url=f"{provider.authorize_url}?{urlencode(params)}",
        redirect_uri=relay_url,
        verifier=verifier,
        scopes=wanted,
    )


async def _token_request(provider: OAuthProvider, form: dict[str, str]) -> dict[str, Any]:
    client = provider.client()
    if client is None:
        raise NotConfigured(provider.id)
    form = {**form, "client_id": client.client_id}
    if client.client_secret:
        form["client_secret"] = client.client_secret
    async with _http() as http:
        response = await http.post(
            provider.token_url, data=form, headers={"Accept": "application/json"}
        )
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or "access_token" not in body:
        error = body.get("error") or f"HTTP {response.status_code}"
        if error == "invalid_grant":
            raise ReauthNeeded(body.get("error_description") or error)
        raise OAuthError(f"{error}: {body.get('error_description', '')}".rstrip(": "))
    return body


def _stored(body: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
    tokens = {
        "access_token": body["access_token"],
        # Some providers only send a refresh token on the first sign-in.
        "refresh_token": body.get("refresh_token") or (previous or {}).get("refresh_token"),
    }
    if body.get("expires_in"):
        tokens["expires_at"] = time.time() + float(body["expires_in"])
    return tokens


async def _account_name(provider: OAuthProvider, access_token: str) -> str | None:
    if not provider.account_url or not provider.account_field:
        return None
    try:
        async with _http() as http:
            response = await http.get(
                provider.account_url, headers={"Authorization": f"Bearer {access_token}"}
            )
        value = response.json().get(provider.account_field) if response.status_code == 200 else None
    except (httpx2.HTTPError, ValueError):
        return None
    return value if isinstance(value, str) and value else None


async def complete(db: Database, pending: PendingSignIn, code: str) -> Connection:
    """Exchange the code and store the tokens on the provider's connection, made if
    it's new. Reconnecting keeps the same connection, so its tools keep working."""
    provider = pending.provider
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": pending.redirect_uri}
    if pending.verifier:
        form["code_verifier"] = pending.verifier
    body = await _token_request(provider, form)
    granted = body["scope"].split() if isinstance(body.get("scope"), str) else pending.scopes
    account = await _account_name(provider, body["access_token"])
    display_name = f"{provider.name} ({account})" if account else provider.name

    connection = await connections.get_by_provider(db, provider.id)
    if connection is None or connection.type != "oauth":
        connection = await connections.create(
            db, ConnectionCreate(type="oauth", provider=provider.id, display_name=display_name)
        )
    await secrets.set(db, connection.id, TOKENS, json.dumps(_stored(body)))
    await connections.set_grant(db, connection.id, display_name, granted, list(provider.api_hosts))
    await connections.set_status(db, connection.id, "connected")
    return await connections.get(db, connection.id)


_refreshing: dict[str, asyncio.Lock] = {}


async def access_token(db: Database, connection: Connection, provider: OAuthProvider) -> str:
    """A current access token, refreshed first if it has expired. Raises ReauthNeeded
    and marks the connection when the user has to sign in again."""
    lock = _refreshing.setdefault(connection.id, asyncio.Lock())
    # One refresh at a time: some providers replace the refresh token on each use.
    async with lock:
        stored = await secrets.get_for_connection(db, connection.id)
        if TOKENS not in stored:
            raise ReauthNeeded("not signed in")
        tokens = json.loads(stored[TOKENS])
        expires_at = tokens.get("expires_at")
        if expires_at is None or expires_at - EXPIRY_MARGIN_SECONDS > time.time():
            return tokens["access_token"]
        if not tokens.get("refresh_token"):
            await connections.set_status(db, connection.id, "needs_reauth", error="the sign-in expired")
            raise ReauthNeeded("the sign-in expired")
        try:
            body = await _token_request(
                provider, {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
            )
        except ReauthNeeded as exc:
            await connections.set_status(db, connection.id, "needs_reauth", error=f"refresh refused: {exc}"[:300])
            raise
        tokens = _stored(body, tokens)
        await secrets.set(db, connection.id, TOKENS, json.dumps(tokens))
        return tokens["access_token"]
