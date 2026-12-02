import contextlib
import io
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route

from app.agent.tools import ToolContext
from app.agent.tools.mcp import CONNECT_MCP_SERVER
from app.auth import mcp as mcp_auth
from app.auth.callbacks import Callback, OAuthCallbacks
from app.db import connections, secrets, threads, tools
from app.models import ApprovalRequest, SignInRequest, ThreadCreate
from app.runtime import executor
from app.services import mcp as mcp_service
from app.services.journal import Journal
from app.services.undo import undo_turn
from app.runtime.scheduler import Runner
from app.tools import mcp as mcp_client

URL = "http://localhost/mcp"
ORIGIN = "http://eink.local"
RELAY = "https://relay.test/"


def _server(*, extra_tool: bool = False) -> MCPServer:
    server = MCPServer("Fake", title="Fake Notes", instructions="Notes for testing.")

    @server.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    @server.tool()
    def shout(text: str) -> str:
        """Shout it."""
        return text.upper()

    if extra_tool:

        @server.tool()
        def whisper(text: str) -> str:
            """Whisper it."""
            return text.lower()

    return server


class Fake:
    """An MCP server on http://localhost, optionally behind OAuth with its own
    authorization server, reached in-process."""

    def __init__(self, server: MCPServer, *, auth: bool = False):
        self.auth = auth
        self.grants: list[str] = []
        self.registered: list[dict] = []
        self.valid = {"tok1", "tok2"}
        self.mcp_app = server.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        self.app = Starlette(
            routes=[
                Route("/.well-known/oauth-protected-resource/mcp", self.prm),
                Route("/.well-known/oauth-authorization-server", self.asm),
                Route("/register", self.register, methods=["POST"]),
                Route("/oauth/token", self.token, methods=["POST"]),
                Mount("/", app=self.guard),
            ]
        )

    async def guard(self, scope, receive, send):
        if self.auth:
            header = dict(scope["headers"]).get(b"authorization", b"").decode()
            if header.removeprefix("Bearer ") not in self.valid:
                meta = 'Bearer resource_metadata="http://localhost/.well-known/oauth-protected-resource/mcp"'
                await Response(status_code=401, headers={"WWW-Authenticate": meta})(scope, receive, send)
                return
        await self.mcp_app(scope, receive, send)

    async def prm(self, _: Request):
        return JSONResponse({"resource": URL, "authorization_servers": ["http://localhost"]})

    async def asm(self, _: Request):
        return JSONResponse(
            {
                "issuer": "http://localhost",
                "authorization_endpoint": "http://localhost/authorize",
                "token_endpoint": "http://localhost/oauth/token",
                "registration_endpoint": "http://localhost/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
        )

    async def register(self, request: Request):
        body = await request.json()
        self.registered.append(body)
        return JSONResponse(body | {"client_id": f"client{len(self.registered)}"}, status_code=201)

    async def token(self, request: Request):
        form = await request.form()
        self.grants.append(form["grant_type"])
        if form["grant_type"] == "authorization_code" and form["code"] == "good-code":
            return JSONResponse(
                {"access_token": "tok1", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "r1"}
            )
        if form["grant_type"] == "refresh_token" and form["refresh_token"] == "r1":
            return JSONResponse(
                {"access_token": "tok2", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "r1"}
            )
        return JSONResponse({"error": "invalid_grant"}, status_code=400)


@pytest.fixture
def fake(monkeypatch):
    """`async with fake(server, auth=...) as f:` serves it in-process. The server's
    lifespan has to run in the test's own task."""

    @contextlib.asynccontextmanager
    async def serving(server: MCPServer | None = None, **kw):
        f = Fake(server or _server(), **kw)
        monkeypatch.setattr(
            mcp_client,
            "_http",
            lambda auth: httpx2.AsyncClient(
                auth=auth, transport=httpx2.ASGITransport(app=f.app), timeout=10
            ),
        )
        async with f.mcp_app.router.lifespan_context(f.mcp_app):
            yield f

    return serving


def _ctx(db, asked, *, journal=None, answer="approved", callbacks=None, on_sign_in=None):
    async def ask_user(request):
        asked.append(request)
        if isinstance(request, SignInRequest):
            return await on_sign_in(request)
        return answer

    return ToolContext(
        db=db,
        runner=None,
        journal=journal,
        ask_user=ask_user,
        relay_url=RELAY,
        origin=ORIGIN,
        oauth_callbacks=callbacks or OAuthCallbacks(),
    )


async def _connect(ctx):
    ok, output = await CONNECT_MCP_SERVER.call(ctx, json.dumps({"url": URL}))
    assert ok, output
    return json.loads(output)


async def test_connect_saves_the_tools_and_they_run(db, fake):
    asked = []
    async with fake():
        out = await _connect(_ctx(db, asked))
        assert await executor.call_tool(db, "fake_add", {"a": 2, "b": 3}) == {"result": 5}
        assert await executor.call_tool(db, "fake_shout", {"text": "hi"}) == {"result": "HI"}

    assert out["result"] == "connected" and out["server"] == "Fake Notes"
    assert sorted(out["tools_added"]) == ["fake_add", "fake_shout"]
    (approval,) = asked
    assert isinstance(approval, ApprovalRequest) and approval.title == "Connect to localhost?"
    conn = await connections.get(db, out["connection_id"])
    assert conn.type == "mcp" and conn.url == URL and conn.status == "connected"
    add = await tools.get_by_name(db, "fake_add")
    assert add.kind == "mcp" and add.config["remote_name"] == "add"
    assert add.input_schema["properties"]["a"]["type"] == "integer"


async def test_list_integrations_counts_mcp_tools_instead_of_listing_them(db, fake):
    from app.agent.tools.integrations import INTEGRATION_TOOLS
    from app.models import NamespaceCreate, ToolCreate
    from app.services import tools as tool_service

    async with fake():
        await _connect(_ctx(db, []))
    ns = await tool_service.create_namespace(db, NamespaceCreate(name="bus", description="Buses"))
    await tool_service.create(
        db,
        ToolCreate(
            name="bus_times", description="Bus times.", kind="code", namespace_id=ns.id,
            input_schema={"type": "object", "properties": {}},
            config={"source": "async def run(inputs, ctx):\n    return 1"},
        ),
    )

    list_tool = next(t for t in INTEGRATION_TOOLS if t.name == "list_integrations")
    ok, output = await list_tool.call(_ctx(db, []), "{}")
    assert ok, output
    services = {s["namespace"]: s for s in json.loads(output)["services"]}
    assert services["fake"] == {
        "namespace": "fake", "description": services["fake"]["description"],
        "kind": "mcp", "connection": "Fake Notes", "tool_count": 2,
    }
    assert services["bus"]["tools"] == ["bus_times"] and services["bus"]["kind"] == "code"


async def test_reconnect_syncs_without_asking(db, fake):
    async with fake():
        await _connect(_ctx(db, []))
    asked = []
    async with fake(_server(extra_tool=True)):
        out = await _connect(_ctx(db, asked))
    assert asked == [] and out["tools_added"] == ["fake_whisper"]


async def test_declined_contacts_nothing(db, fake):
    async with fake():
        out = await _connect(_ctx(db, [], answer="declined"))
    assert out == {"result": "declined"}
    assert await connections.get_by_url(db, URL) is None


async def test_undo_removes_the_tools(db, fake):
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    async with fake():
        await _connect(_ctx(db, [], journal=Journal(db, turn.id)))
    await undo_turn(db, Runner(db), turn.id)
    assert await tools.get_by_name(db, "fake_add") is None
    # The connection stays, so connecting again doesn't ask.
    assert await connections.get_by_url(db, URL) is not None


async def test_sign_in_through_the_relay(db, fake):
    callbacks = OAuthCallbacks()

    async def on_sign_in(request: SignInRequest):
        # The user signs in; the relay brings the browser back with a code.
        query = parse_qs(urlsplit(request.url).query)
        assert query["state"] == [request.id]
        assert query["redirect_uri"] == [mcp_auth.redirect_uri(RELAY, ORIGIN)]
        assert callbacks.deliver(Callback(state=request.id, code="good-code"))
        return "approved"

    asked = []
    async with fake(auth=True) as server:
        out = await _connect(_ctx(db, asked, callbacks=callbacks, on_sign_in=on_sign_in))
        # An automation reuses the stored token without anyone to ask.
        assert await executor.call_tool(db, "fake_add", {"a": 1, "b": 1}) == {"result": 2}

    assert out["result"] == "connected", out
    assert [type(r) for r in asked] == [ApprovalRequest, SignInRequest]
    assert server.registered[0]["redirect_uris"] == [
        "https://relay.test/?return_to=http%3A%2F%2Feink.local%2Foauth%2Fcallback"
    ]
    stored = await secrets.get_for_connection(db, out["connection_id"])
    assert json.loads(stored[mcp_auth.TOKENS])["access_token"] == "tok1"


async def test_cancelled_sign_in(db, fake):
    async def on_sign_in(_):
        return "cancelled"

    async with fake(auth=True):
        out = await _connect(_ctx(db, [], on_sign_in=on_sign_in))
    assert out["result"] == "cancelled"


async def test_refused_sign_in(db, fake):
    callbacks = OAuthCallbacks()

    async def on_sign_in(request):
        callbacks.deliver(Callback(state=request.id, error="access_denied"))
        return "declined"

    async with fake(auth=True):
        out = await _connect(_ctx(db, [], callbacks=callbacks, on_sign_in=on_sign_in))
    assert out["result"] == "declined" and "access_denied" in out["error"]


async def _sign_in(db, server):
    callbacks = OAuthCallbacks()

    async def on_sign_in(request):
        callbacks.deliver(Callback(state=request.id, code="good-code"))
        return "approved"

    out = await _connect(_ctx(db, [], callbacks=callbacks, on_sign_in=on_sign_in))
    return out["connection_id"]


async def test_an_expired_token_is_refreshed_not_signed_in_again(db, fake):
    async with fake(auth=True) as server:
        conn_id = await _sign_in(db, server)
        stored = json.loads((await secrets.get_for_connection(db, conn_id))[mcp_auth.TOKENS])
        stored["expires_at"] = time.time() - 10
        await secrets.set(db, conn_id, mcp_auth.TOKENS, json.dumps(stored))
        server.valid = {"tok2"}

        assert await executor.call_tool(db, "fake_add", {"a": 2, "b": 2}) == {"result": 4}
    assert server.grants == ["authorization_code", "refresh_token"]
    stored = json.loads((await secrets.get_for_connection(db, conn_id))[mcp_auth.TOKENS])
    assert stored["access_token"] == "tok2" and stored["expires_at"] > time.time()


async def test_a_lost_sign_in_marks_the_connection(db, fake):
    async with fake(auth=True) as server:
        conn_id = await _sign_in(db, server)
        server.valid = set()
        with pytest.raises(executor.ToolError, match="sign in again"):
            await executor.call_tool(db, "fake_add", {"a": 1, "b": 1})
    assert (await connections.get(db, conn_id)).status == "needs_reauth"


async def test_no_web_app_address_means_no_sign_in(db, fake):
    ctx = _ctx(db, [])
    ctx = ToolContext(db=db, runner=None, ask_user=ctx.ask_user, relay_url=RELAY)
    async with fake(auth=True):
        out = await _connect(ctx)
    assert out["result"] == "needs_sign_in"


async def test_server_urls_are_checked(db):
    for bad in ["http://example.com/mcp", "ftp://x/mcp", "https://user:pw@x.com/mcp", "notaurl"]:
        with pytest.raises(mcp_service.InvalidServerUrl):
            mcp_service.check_url(bad)
    assert mcp_service.check_url("https://mcp.notion.com/mcp") == "https://mcp.notion.com/mcp"


def test_callback_route(tmp_path):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as client:
        resp = client.get("/oauth/callback?code=x&state=unknown")
        assert resp.status_code == 400 and "expired" in resp.text

        async def wait():
            return await client.app.state.oauth_callbacks.expect("s1")

        future = client.portal.start_task_soon(wait)
        while "s1" not in client.app.state.oauth_callbacks._waiting:
            time.sleep(0.01)
        resp = client.get("/oauth/callback?code=c1&state=s1&extra=x")
        assert resp.status_code == 200 and "signed in" in resp.text
        assert resp.headers["referrer-policy"] == "no-referrer"
        assert future.result(timeout=2) == Callback(state="s1", code="c1")


def _prefixed_server() -> MCPServer:
    """Like Lucid: tool names already start with the server's name."""
    server = MCPServer("Fake")

    @server.tool()
    def fake_lookup(q: str) -> str:
        """Look it up."""
        return q

    @server.tool()
    def fake_find(q: str) -> str:
        """Find it."""
        return q

    @server.tool()
    def shout(text: str) -> str:
        """Shout it."""
        return text.upper()

    return server


async def test_server_prefixes_are_not_doubled(db, fake):
    from app.db import automations
    from app.models import AutomationCreate
    from app.services import tools as tool_service

    async with fake(_prefixed_server()):
        out = await _connect(_ctx(db, []))
    assert sorted(out["tools_added"]) == ["fake_find", "fake_lookup", "fake_shout"]

    # Tools saved before the fix had doubled names; reconnecting renames them, except
    # one an automation calls.
    for name in ("fake_lookup", "fake_find"):
        tool = await tools.get_by_name(db, name)
        await tool_service.patch(db, tool.id, tool_service.ToolPatch(name=f"fake_{name}"))
    await automations.create(
        db,
        AutomationCreate(
            name="find",
            schedule={"kind": "manual"},
            tool="fake_fake_find",
            inputs={"q": "x"},
            output_key="fake.found",
        ),
    )
    async with fake(_prefixed_server()):
        out = await _connect(_ctx(db, []))
    assert out["tools_updated"] == ["fake_lookup"]
    assert await tools.get_by_name(db, "fake_lookup") is not None
    assert await tools.get_by_name(db, "fake_fake_find") is not None


async def test_images_come_back_as_data_urls(db, fake):
    from mcp.server.mcpserver import Image as McpImage
    from PIL import Image

    from app.agent.tools.base import format_output
    from app.tools.builtin.panel_image import PanelImageTool

    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "red").save(buf, format="PNG")
    server = _server()

    @server.tool()
    def snapshot() -> McpImage:
        """A picture."""
        return McpImage(data=buf.getvalue(), format="png")

    async with fake(server):
        await _connect(_ctx(db, []))
        out = await executor.call_tool(db, "fake_snapshot", {})

    (image,) = out["images"]
    assert image.startswith("data:image/png;base64,")
    assert "base64" not in format_output(out) and "image/png" in format_output(out)

    fitted = await PanelImageTool().run({"image": out, "width": 100, "height": 60}, {})
    assert (fitted["width"], fitted["height"]) == (100, 60)
