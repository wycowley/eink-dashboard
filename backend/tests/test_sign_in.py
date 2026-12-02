import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest

from app.auth.callbacks import Callback, OAuthCallbacks
from app.db import connections
from app.models import ConnectionCreate
from app.services.sign_in import CannotSignIn, SignIns

from .test_oauth import ORIGIN, RELAY, _sign_in, server  # noqa: F401


def _state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


async def _settle(sign_ins, connection_id):
    for _ in range(100):
        if sign_ins.get(connection_id).status != "signing_in":
            return sign_ins.get(connection_id)
        await asyncio.sleep(0.01)
    raise AssertionError("still signing in")


async def test_oauth_reconnect_keeps_connection_and_scopes(db, server):
    first = await _sign_in(db)
    await connections.set_status(db, first["connection_id"], "needs_reauth", error="expired")
    callbacks = OAuthCallbacks()
    sign_ins = SignIns(db, callbacks)

    attempt = await sign_ins.start(first["connection_id"], relay_url=RELAY, origin=ORIGIN)
    assert attempt.status == "signing_in"
    assert "cal.read" in parse_qs(urlsplit(attempt.url).query)["scope"][0]
    assert callbacks.deliver(Callback(state=_state(attempt.url), code="good-code"))

    assert (await _settle(sign_ins, first["connection_id"])).status == "connected"
    connection = await connections.get(db, first["connection_id"])
    assert connection.status == "connected"
    assert len(await connections.list_all(db)) == 1


async def test_oauth_reconnect_declined(db, server):
    first = await _sign_in(db)
    callbacks = OAuthCallbacks()
    sign_ins = SignIns(db, callbacks)
    attempt = await sign_ins.start(first["connection_id"], relay_url=RELAY, origin=ORIGIN)
    callbacks.deliver(Callback(state=_state(attempt.url), error="access_denied"))
    assert (await _settle(sign_ins, first["connection_id"])).status == "declined"


async def test_reconnect_times_out(db, server):
    first = await _sign_in(db)
    sign_ins = SignIns(db, OAuthCallbacks(), wait_seconds=0.05)
    await sign_ins.start(first["connection_id"], relay_url=RELAY, origin=ORIGIN)
    assert (await _settle(sign_ins, first["connection_id"])).status == "timed_out"


async def test_api_key_connection_cannot_sign_in(db):
    connection = await connections.create(
        db, ConnectionCreate(type="api_key", provider="x", display_name="X")
    )
    with pytest.raises(CannotSignIn):
        await SignIns(db, OAuthCallbacks()).start(connection.id, relay_url=RELAY, origin=ORIGIN)


async def test_fresh_mcp_storage_ignores_stored_tokens_until_new_ones(db):
    from mcp.client.auth.oauth2 import OAuthToken

    from app.auth.mcp import SecretsTokenStorage

    connection = await connections.create(
        db, ConnectionCreate(type="mcp", provider="h", display_name="H", url="https://h.test/mcp")
    )
    await SecretsTokenStorage(db, connection.id, None).set_tokens(OAuthToken(access_token="old"))
    fresh = SecretsTokenStorage(db, connection.id, None, fresh=True)
    assert await fresh.get_tokens() is None
    await fresh.set_tokens(OAuthToken(access_token="new"))
    assert (await fresh.get_tokens()).access_token == "new"
