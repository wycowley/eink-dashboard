"""Signing in again to an OAuth or MCP connection from the connections page, outside a
chat turn. The browser opens the provider's page, and the relay's callback finishes it."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth.oauth2 import AuthorizationCodeResult

from app.auth import mcp as mcp_auth
from app.auth import oauth, providers
from app.auth.callbacks import Callback, OAuthCallbacks
from app.db.database import Database
from app.models import Connection

from . import connections as connection_service
from . import mcp as mcp_service

log = logging.getLogger(__name__)

WAIT_SECONDS = 600.0

Status = Literal["signing_in", "connected", "declined", "timed_out", "failed"]


class CannotSignIn(ValueError):
    pass


@dataclass
class Attempt:
    status: Status = "signing_in"
    # The provider's page, when the user has to sign in.
    url: str | None = None
    error: str | None = None


class SignIns:
    """At most one sign-in per connection. Lives on `app.state`."""

    def __init__(self, db: Database, callbacks: OAuthCallbacks, *, wait_seconds: float = WAIT_SECONDS):
        self._db = db
        self._callbacks = callbacks
        self._wait_seconds = wait_seconds
        self._attempts: dict[str, Attempt] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def get(self, connection_id: str) -> Attempt | None:
        return self._attempts.get(connection_id)

    async def start(self, connection_id: str, *, relay_url: str, origin: str) -> Attempt:
        """Returns once the sign-in page is ready, or the connection works without one."""
        connection = await connection_service.get(self._db, connection_id)
        if connection.type not in ("oauth", "mcp"):
            raise CannotSignIn("only signed-in connections can reconnect")
        if connection.type == "mcp" and not connection.url:
            raise CannotSignIn("this connection has no server URL")
        self._stop(connection_id)
        attempt = Attempt()
        self._attempts[connection_id] = attempt
        opened: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        task = asyncio.create_task(self._run(connection, attempt, opened, relay_url, origin))
        self._tasks[connection_id] = task
        await asyncio.wait({opened, task}, return_when=asyncio.FIRST_COMPLETED)
        return attempt

    async def shutdown(self) -> None:
        for connection_id in list(self._tasks):
            self._stop(connection_id)

    def _stop(self, connection_id: str) -> None:
        task = self._tasks.pop(connection_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def _run(
        self,
        connection: Connection,
        attempt: Attempt,
        opened: asyncio.Future[None],
        relay_url: str,
        origin: str,
    ) -> None:
        states: list[str] = []

        def expect(state: str, url: str) -> asyncio.Future[Callback]:
            states.append(state)
            future = self._callbacks.expect(state)
            attempt.url = url
            if not opened.done():
                opened.set_result(None)
            return future

        try:
            async with asyncio.timeout(self._wait_seconds):
                if connection.type == "oauth":
                    await self._oauth(connection, attempt, expect, relay_url, origin)
                else:
                    await self._mcp(connection, attempt, expect, relay_url, origin)
        except TimeoutError:
            attempt.status = "timed_out"
        except Exception as exc:
            log.exception("sign-in to connection %s failed", connection.id)
            attempt.status, attempt.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        finally:
            for state in states:
                self._callbacks.forget(state)
            if attempt.status == "signing_in":
                attempt.status = "failed"
            if self._tasks.get(connection.id) is asyncio.current_task():
                del self._tasks[connection.id]

    async def _oauth(self, connection, attempt, expect, relay_url, origin) -> None:
        provider = providers.get(connection.provider)
        if provider is None or provider.client() is None:
            attempt.status, attempt.error = "failed", "This dashboard has no sign-in set up for it."
            return
        pending = oauth.start(
            provider, [], relay_url=relay_url, origin=origin, granted=connection.scopes
        )
        answer = await expect(pending.state, pending.url)
        if answer.error or not answer.code:
            attempt.status = "declined"
            attempt.error = answer.error_description or answer.error
            return
        try:
            await oauth.complete(self._db, pending, answer.code)
        except (oauth.OAuthError, oauth.ReauthNeeded) as exc:
            attempt.status, attempt.error = "failed", f"{provider.name} refused the sign-in: {exc}"[:500]
            return
        attempt.status = "connected"

    async def _mcp(self, connection, attempt, expect, relay_url, origin) -> None:
        waiting: dict[str, asyncio.Future[Callback]] = {}

        async def open_page(url: str) -> None:
            state = (parse_qs(urlsplit(url).query).get("state") or [""])[0]
            waiting["callback"] = expect(state, url)

        async def wait() -> AuthorizationCodeResult:
            result = await waiting["callback"]
            if result.error or not result.code:
                raise mcp_auth.SignInRefused(result.error_description or result.error or "no code")
            return AuthorizationCodeResult(code=result.code, state=result.state, iss=result.iss)

        result = await mcp_service.connect(
            self._db,
            connection.url,
            sign_in=mcp_auth.SignIn(open=open_page, wait=wait),
            redirect_uri=mcp_auth.redirect_uri(relay_url, origin),
            fresh_sign_in=True,
        )
        attempt.status = result.outcome if result.outcome in ("connected", "declined") else "failed"
        attempt.error = result.error
