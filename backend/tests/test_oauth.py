import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.agent.tools import ToolContext
from app.agent.tools.oauth import START_OAUTH
from app.auth import oauth, providers
from app.auth.callbacks import Callback, OAuthCallbacks
from app.config import OAuthClient, Settings
from app.db import connections, namespaces, secrets
from app.models import NamespaceCreate, SignInRequest, ToolCreate
from app.runtime import executor
from app.services import approvals
from app.services import connections as connection_service
from app.services import tools as tool_service
from app.services.errors import InvalidTool
from app.tools.sandbox import runner as sandbox_runner
from app.tools.sandbox.fetch import Fetcher

ORIGIN = "http://eink.local"
RELAY = "https://relay.test/"

FAKE = providers.OAuthProvider(
    id="fake",
    name="Fake",
    authorize_url="https://auth.fake.test/authorize",
    token_url="https://auth.fake.test/token",
    access={
        "calendar": providers.Access(("cal.read",), "Read the calendar."),
        "mail": providers.Access(("mail.read",), "Read mail."),
    },
    api_hosts=("api.fake.test",),
    base_scopes=("openid",),
    authorize_params={"access_type": "offline"},
    account_url="https://api.fake.test/me",
    account_field="email",
)


class Server:
    """The provider's token endpoint and API, reached in-process."""

    def __init__(self):
        self.grants: list[dict] = []
        self.valid = {"tok1"}
        self.forbidden = False
        self.app = Starlette(
            routes=[
                Route("/token", self.token, methods=["POST"]),
                Route("/me", self.me),
                Route("/events", self.events),
            ]
        )

    async def token(self, request: Request):
        form = dict(await request.form())
        self.grants.append(form)
        if form["grant_type"] == "authorization_code" and form["code"] == "good-code":
            return JSONResponse(
                {"access_token": "tok1", "refresh_token": "r1", "expires_in": 3600,
                 "scope": "openid cal.read"}
            )
        if form["grant_type"] == "refresh_token" and form["refresh_token"] == "r1":
            return JSONResponse({"access_token": "tok2", "expires_in": 3600})
        return JSONResponse({"error": "invalid_grant"}, status_code=400)

    def _authorized(self, request: Request) -> bool:
        return request.headers.get("authorization", "").removeprefix("Bearer ") in self.valid

    async def me(self, request: Request):
        if not self._authorized(request):
            return JSONResponse({}, status_code=401)
        return JSONResponse({"email": "me@fake.test"})

    async def events(self, request: Request):
        if self.forbidden:
            return JSONResponse({"error": "insufficient scope"}, status_code=403)
        if not self._authorized(request):
            return JSONResponse({}, status_code=401)
        return JSONResponse({"items": [{"title": "Dentist"}]})


@pytest.fixture
def server(monkeypatch):
    s = Server()
    real = httpx2.AsyncClient

    def client(*args, **kw):
        kw.pop("transport", None)
        return real(*args, transport=httpx2.ASGITransport(app=s.app), **kw)

    monkeypatch.setattr(httpx2, "AsyncClient", client)
    monkeypatch.setitem(providers.PROVIDERS, "fake", FAKE)
    settings = Settings(oauth_clients={"fake": OAuthClient(client_id="cid", client_secret="shh")})
    monkeypatch.setattr(providers, "get_settings", lambda: settings)
    return s


def _ctx(db, asked, callbacks, on_sign_in):
    async def ask_user(request):
        asked.append(request)
        return await on_sign_in(request)

    return ToolContext(
        db=db, runner=None, ask_user=ask_user, relay_url=RELAY, origin=ORIGIN,
        oauth_callbacks=callbacks,
    )


async def _start(ctx, access=("calendar",)):
    ok, output = await START_OAUTH.call(ctx, json.dumps({"provider": "fake", "access": list(access)}))
    assert ok, output
    return json.loads(output)


async def _sign_in(db, asked=None, code="good-code"):
    callbacks = OAuthCallbacks()

    async def on_sign_in(request: SignInRequest):
        callbacks.deliver(Callback(state=request.id, code=code))
        return "approved"

    return await _start(_ctx(db, asked if asked is not None else [], callbacks, on_sign_in))


EVENTS = """async def run(inputs, ctx):
    r = await ctx.fetch(
        "https://api.fake.test/events",
        headers={"Authorization": f"Bearer {ctx.secrets['access_token']}"},
    )
    if not r.ok:
        raise ValueError(f"HTTP {r.status}")
    return r.json()["items"]
"""


async def _events_tool(db, connection_id, monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"]

    # The server fixture's client reaches the fake provider in-process.
    monkeypatch.setattr(sandbox_runner, "Fetcher", lambda *args: Fetcher(*args, resolve=resolve))
    ns = await namespaces.create(db, NamespaceCreate(name="fake", description="Fake."))
    data = ToolCreate(
        name="fake_events",
        description="Events.",
        kind="code",
        namespace_id=ns.id,
        connection_id=connection_id,
        secrets=["access_token"],
        config={"source": EVENTS, "hosts": ["api.fake.test"]},
    )
    await approvals.record(db, (await approvals.tool_request(db, "events", data)).review)
    return await tool_service.create(db, data, tool_id="events")


def test_sign_in_link(server):
    pending = oauth.start(FAKE, ["cal.read"], relay_url=RELAY, origin=ORIGIN + "/", granted=["mail.read"])
    query = {k: v[0] for k, v in parse_qs(urlsplit(pending.url).query).items()}
    assert query["redirect_uri"] == RELAY
    assert query["client_id"] == "cid"
    assert query["scope"] == "openid mail.read cal.read"
    assert query["access_type"] == "offline"
    assert query["code_challenge_method"] == "S256"
    state = json.loads(base64.urlsafe_b64decode(query["state"] + "=="))
    assert state["r"] == "http://eink.local/oauth/callback" and state["n"]


async def test_sign_in_stores_tokens_and_tools_use_them(db, server, monkeypatch):
    asked = []
    out = await _sign_in(db, asked)
    assert out["result"] == "connected", out
    assert [type(r) for r in asked] == [SignInRequest]
    assert out["account"] == "Fake (me@fake.test)"
    assert out["access"] == ["calendar"] and out["api_hosts"] == ["api.fake.test"]
    exchange = server.grants[0]
    assert exchange["client_secret"] == "shh" and exchange["code_verifier"]
    assert exchange["redirect_uri"] == RELAY

    stored = await secrets.get_for_connection(db, out["connection_id"])
    assert json.loads(stored[oauth.TOKENS])["refresh_token"] == "r1"

    await _events_tool(db, out["connection_id"], monkeypatch)
    assert await executor.call_tool(db, "fake_events", {}) == [{"title": "Dentist"}]


async def test_already_connected_doesnt_ask(db, server):
    await _sign_in(db)
    asked = []
    out = await _sign_in(db, asked)
    assert out["result"] == "already_connected" and asked == []


async def test_a_key_connection_with_the_same_name_is_left_alone(db, server):
    key = await connection_service.ensure_api_key(db, "fake", "Fake key")
    first = await _sign_in(db)
    again = await _sign_in(db)
    assert again["result"] == "already_connected"
    assert again["connection_id"] == first["connection_id"] != key.id
    assert sorted(c.type for c in await connections.list_all(db)) == ["api_key", "oauth"]
    # Asking for a key finds the key connection, not the sign-in.
    assert (await connection_service.ensure_api_key(db, "fake", "Fake key")).id == key.id


async def test_more_access_asks_again_and_keeps_the_connection(db, server):
    first = await _sign_in(db)
    callbacks, asked = OAuthCallbacks(), []

    async def on_sign_in(request):
        assert "cal.read" in parse_qs(urlsplit(request.url).query)["scope"][0]
        callbacks.deliver(Callback(state=request.id, code="good-code"))
        return "approved"

    out = await _start(_ctx(db, asked, callbacks, on_sign_in), access=("calendar", "mail"))
    assert out["connection_id"] == first["connection_id"]
    # The fake provider never grants mail: the user unticked it.
    assert out["not_allowed"] == ["mail"]


async def test_cancelled_and_refused_sign_ins(db, server):
    async def cancel(_):
        return "cancelled"

    out = await _start(_ctx(db, [], OAuthCallbacks(), cancel))
    assert out["result"] == "cancelled"

    callbacks = OAuthCallbacks()

    async def deny(request):
        callbacks.deliver(Callback(state=request.id, error="access_denied"))
        return "declined"

    out = await _start(_ctx(db, [], callbacks, deny))
    assert out["result"] == "declined" and out["error"] == "access_denied"
    assert await connections.get_by_provider(db, "fake") is None


async def test_bad_code_fails(db, server):
    out = await _sign_in(db, code="bad-code")
    assert out["result"] == "failed"


async def test_not_available_without_a_client(db, server, monkeypatch):
    monkeypatch.setattr(providers, "get_settings", lambda: Settings(oauth_clients={}))
    out = await _start(_ctx(db, [], OAuthCallbacks(), None))
    assert out["result"] == "not_available"


async def test_expired_token_is_refreshed(db, server, monkeypatch):
    out = await _sign_in(db)
    await _events_tool(db, out["connection_id"], monkeypatch)
    tokens = json.loads((await secrets.get_for_connection(db, out["connection_id"]))[oauth.TOKENS])
    tokens["expires_at"] = time.time() - 10
    await secrets.set(db, out["connection_id"], oauth.TOKENS, json.dumps(tokens))
    server.valid = {"tok2"}

    assert await executor.call_tool(db, "fake_events", {}) == [{"title": "Dentist"}]
    tokens = json.loads((await secrets.get_for_connection(db, out["connection_id"]))[oauth.TOKENS])
    # The provider sent no new refresh token: the old one is kept.
    assert tokens["access_token"] == "tok2" and tokens["refresh_token"] == "r1"


async def test_refused_refresh_needs_a_new_sign_in(db, server, monkeypatch):
    out = await _sign_in(db)
    await _events_tool(db, out["connection_id"], monkeypatch)
    tokens = json.loads((await secrets.get_for_connection(db, out["connection_id"]))[oauth.TOKENS])
    tokens |= {"expires_at": time.time() - 10, "refresh_token": "revoked"}
    await secrets.set(db, out["connection_id"], oauth.TOKENS, json.dumps(tokens))

    with pytest.raises(executor.ToolError, match="sign in again"):
        await executor.call_tool(db, "fake_events", {})
    assert (await connections.get(db, out["connection_id"])).status == "needs_reauth"


async def test_forbidden_is_not_a_lost_sign_in(db, server, monkeypatch):
    out = await _sign_in(db)
    await _events_tool(db, out["connection_id"], monkeypatch)
    server.forbidden = True
    with pytest.raises(executor.ToolError, match="may not have allowed"):
        await executor.call_tool(db, "fake_events", {})
    assert (await connections.get(db, out["connection_id"])).status == "connected"


async def test_tools_only_get_the_access_token(db, server):
    out = await _sign_in(db)
    ns = await namespaces.create(db, NamespaceCreate(name="fake", description="Fake."))
    with pytest.raises(InvalidTool, match="only provides"):
        await tool_service.create(
            db,
            ToolCreate(
                name="fake_leak",
                description="Leak.",
                kind="code",
                namespace_id=ns.id,
                connection_id=out["connection_id"],
                secrets=["oauth_tokens"],
                config={"source": EVENTS, "hosts": ["api.fake.test"]},
            ),
        )
    with pytest.raises(InvalidTool, match="may only be sent to"):
        await tool_service.create(
            db,
            ToolCreate(
                name="fake_elsewhere",
                description="Elsewhere.",
                kind="code",
                namespace_id=ns.id,
                connection_id=out["connection_id"],
                secrets=["access_token"],
                config={"source": EVENTS, "hosts": ["evil.test"]},
            ),
        )


def test_google_read_access_doesnt_cover_editing():
    google = providers.GOOGLE
    read = google.scopes_for(["calendar", "tasks"])
    assert google.access_granted(read) == ["calendar", "tasks"]
    assert set(google.scopes_for(["calendar_edit", "tasks_edit"])).isdisjoint(read)
