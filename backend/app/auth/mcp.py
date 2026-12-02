"""Credentials for remote MCP servers, through the MCP SDK's OAuth client.

The SDK runs the whole MCP auth spec (discovery, client registration, PKCE, token
refresh) on a 401. We give it storage in the secrets table and a `SignIn` that
shows the user the provider's page and waits for the relay to bring them back.
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import quote

from mcp.client.auth.oauth2 import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthClientProvider,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)

from app.db import secrets
from app.db.database import Database

TOKENS = "mcp_tokens"
CLIENT = "mcp_client"
# What sign-in discovered about the server: its token endpoint and resource.
SERVERS = "mcp_auth_servers"
CLIENT_NAME = "E-ink Dashboard"
CALLBACK_PATH = "/oauth/callback"


class SignInNeeded(Exception):
    """The server wants the user to sign in, and there is no user to ask."""


class SignInStopped(Exception):
    """The user closed the sign-in card, or never came back: "cancelled" or "timed_out"."""

    def __init__(self, result: str):
        super().__init__(f"sign-in {result}")
        self.result = result


class SignInRefused(Exception):
    """The provider sent back an error instead of a code, e.g. the user clicked Deny."""


@dataclass(frozen=True)
class SignIn:
    """Shows the user the provider's sign-in page (`open(url)`), then waits for the
    code (`wait()`). Only exists inside a chat turn."""

    open: Callable[[str], Awaitable[None]]
    wait: Callable[[], Awaitable[AuthorizationCodeResult]]


def redirect_uri(relay_url: str, origin: str) -> str:
    """The relay, told where to send the browser: the web app's own address."""
    return f"{relay_url}?return_to={quote(origin.rstrip('/') + CALLBACK_PATH, safe='')}"


class SecretsTokenStorage:
    """The SDK's TokenStorage on a connection's secrets. Keeps the absolute expiry,
    which the SDK only holds in memory."""

    def __init__(
        self, db: Database, connection_id: str, redirect_uri: str | None, *, fresh: bool = False
    ):
        self._db = db
        self._connection_id = connection_id
        self._redirect_uri = redirect_uri
        # Ignore stored tokens until new ones are saved, so the server asks for a sign-in.
        self._fresh = fresh
        self.expires_at: float | None = None

    async def _get(self, name: str) -> dict | None:
        stored = await secrets.get_for_connection(self._db, self._connection_id)
        return json.loads(stored[name]) if name in stored else None

    async def get_tokens(self) -> OAuthToken | None:
        if self._fresh:
            return None
        data = await self._get(TOKENS)
        if data is None:
            return None
        self.expires_at = data.pop("expires_at", None)
        return OAuthToken.model_validate(data)

    async def set_tokens(self, tokens: OAuthToken) -> None:
        data = tokens.model_dump(mode="json", exclude_none=True)
        if tokens.expires_in:
            data["expires_at"] = time.time() + tokens.expires_in
        await secrets.set(self._db, self._connection_id, TOKENS, json.dumps(data))
        self._fresh = False

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        data = await self._get(CLIENT)
        if data is None:
            return None
        client = OAuthClientInformationFull.model_validate(data)
        # Registered for another address of the web app: register again.
        if self._redirect_uri and [str(u) for u in client.redirect_uris or []] != [self._redirect_uri]:
            return None
        return client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await secrets.set(
            self._db,
            self._connection_id,
            CLIENT,
            client_info.model_dump_json(exclude_none=True),
        )

    async def get_servers(self) -> tuple[OAuthMetadata | None, ProtectedResourceMetadata | None]:
        data = await self._get(SERVERS) or {}
        oauth, prm = data.get("oauth"), data.get("resource")
        return (
            OAuthMetadata.model_validate(oauth) if oauth else None,
            ProtectedResourceMetadata.model_validate(prm) if prm else None,
        )

    async def set_servers(
        self, oauth: OAuthMetadata | None, prm: ProtectedResourceMetadata | None
    ) -> None:
        data = {
            "oauth": oauth.model_dump(mode="json", exclude_none=True) if oauth else None,
            "resource": prm.model_dump(mode="json", exclude_none=True) if prm else None,
        }
        await secrets.set(self._db, self._connection_id, SERVERS, json.dumps(data))

    async def stored_redirect_uri(self) -> str | None:
        data = await self._get(CLIENT)
        uris = (data or {}).get("redirect_uris") or []
        return uris[0] if uris else None


class _Provider(OAuthClientProvider):
    """The SDK keeps a token's expiry and the servers it discovered in memory only. We
    open a new client for every call, so they are stored with the tokens and restored."""

    async def _initialize(self) -> None:
        await super()._initialize()
        storage = self.context.storage
        if not isinstance(storage, SecretsTokenStorage):
            return
        # Without the expiry, a stored token looks valid forever: an expired one gets a
        # 401 and a whole new sign-in instead of a refresh.
        if storage.expires_at is not None:
            self.context.token_expiry_time = storage.expires_at
        # Without the servers, a refresh guesses the token endpoint as <server>/token.
        oauth, prm = await storage.get_servers()
        if self.context.oauth_metadata is None:
            self.context.oauth_metadata = oauth
        if self.context.protected_resource_metadata is None:
            self.context.protected_resource_metadata = prm

    async def _handle_token_response(self, response) -> None:
        await super()._handle_token_response(response)
        storage = self.context.storage
        if isinstance(storage, SecretsTokenStorage) and self.context.oauth_metadata:
            await storage.set_servers(
                self.context.oauth_metadata, self.context.protected_resource_metadata
            )


class _QuietStops(logging.Filter):
    """The SDK logs every sign-in that doesn't finish as an error with a traceback. Ours
    are expected and reported through the connection's status."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not isinstance(exc, (SignInNeeded, SignInStopped, SignInRefused))


logging.getLogger("mcp.client.auth.oauth2").addFilter(_QuietStops())


async def _no_user(_: str) -> None:
    raise SignInNeeded()


async def _no_code() -> AuthorizationCodeResult:
    raise SignInNeeded()


async def provider(
    db: Database,
    connection_id: str,
    server_url: str,
    *,
    redirect_uri: str | None = None,
    sign_in: SignIn | None = None,
    fresh: bool = False,
) -> OAuthClientProvider:
    """Auth for one server. Without `sign_in` (automations, tests of a tool), a server
    that needs a new sign-in raises SignInNeeded instead of waiting for a user."""
    storage = SecretsTokenStorage(db, connection_id, redirect_uri, fresh=fresh)
    uri = redirect_uri or await storage.stored_redirect_uri() or "http://localhost/unused"
    metadata = OAuthClientMetadata(
        client_name=CLIENT_NAME,
        redirect_uris=[uri],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )
    return _Provider(
        server_url=server_url,
        client_metadata=metadata,
        storage=storage,
        redirect_handler=sign_in.open if sign_in else _no_user,
        callback_handler=sign_in.wait if sign_in else _no_code,
    )
