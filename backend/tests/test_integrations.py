import asyncio
import json

import httpx2
import pytest

from app.agent import turns as agent_turns
from app.agent.loop import run_turn
from app.agent.tools import ToolContext
from app.agent.turns import BASE_TOOLS
from app.config import Settings
from app.db import connections, secrets, threads, tools
from app.models import ConnectionCreate, HttpToolConfig, NamespaceCreate, ThreadCreate, ToolCreate
from app.runtime import executor
from app.runtime.scheduler import Runner
from app.services import tools as tool_service
from app.services.errors import InvalidTool, UserRequestError
from app.services.journal import Journal
from app.services.undo import undo_turn
from app.tools import http

from .test_agent import FakeLLM, call, text

KEY = "k3y-s3cret"


@pytest.fixture
def server(monkeypatch):
    """Fake HTTP server: set `server.reply`; requests land in `server.requests`."""

    class Server:
        requests: list[httpx2.Request] = []
        reply = httpx2.Response(200, json={"ok": True})

    real = httpx2.AsyncClient

    def handler(request):
        Server.requests.append(request)
        return Server.reply

    monkeypatch.setattr(
        httpx2, "AsyncClient", lambda **kw: real(transport=httpx2.MockTransport(handler), **kw)
    )
    Server.requests = []
    return Server


async def _metro(db, hosts=("api.metro.test",)):
    conn = await connections.create(
        db,
        ConnectionCreate(
            type="api_key", provider="metro", display_name="Metro", allowed_hosts=list(hosts)
        ),
    )
    await secrets.set(db, conn.id, "metro_api_key", KEY)
    ns = await tool_service.create_namespace(db, NamespaceCreate(name="metro", description="Trains"))
    return conn, ns


def _trains_tool(ns, conn, **overrides):
    data = {
        "name": "metro_next_trains",
        "description": "Next trains at a station.",
        "kind": "http",
        "namespace_id": ns.id,
        "input_schema": {
            "type": "object",
            "properties": {
                "station": {"type": "string", "default": "A01"},
                "limit": {"type": "integer"},
            },
        },
        "secrets": ["metro_api_key"],
        "connection_id": conn.id,
        "config": {
            "url": "https://api.metro.test/predictions/{station}",
            "query": {"limit": "{limit}"},
            "headers": {"api_key": "{secret:metro_api_key}"},
            "response_path": "Trains",
        },
    }
    return ToolCreate.model_validate(data | overrides)


# --- the executor ----------------------------------------------------------------


async def test_placeholders_are_filled_and_optional_ones_dropped(server):
    config = HttpToolConfig(
        method="POST",
        url="https://api.x.test/stop/{stop}",
        query={"n": "{n}", "when": "{when}"},
        headers={"Authorization": "Bearer {secret:x_token}"},
        body={"count": "{n}", "label": "stop {stop}", "missing": "{when}"},
    )
    await http.send(config, {"stop": "a b/c", "n": 3}, {"x_token": KEY}, allowed_hosts=["api.x.test"])

    (req,) = server.requests
    assert req.url.raw_path == b"/stop/a%20b%2Fc?n=3"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content) == {"count": 3, "label": "stop a b/c"}


async def test_secrets_only_go_to_allowed_hosts(server):
    config = HttpToolConfig(url="https://evil.test/?k={secret:x_token}")
    with pytest.raises(http.HttpToolError, match="may only be sent to: api.x.test"):
        await http.send(config, {}, {"x_token": KEY}, allowed_hosts=["api.x.test"])
    assert server.requests == []


async def test_redirects_are_not_followed(server):
    server.reply = httpx2.Response(302, headers={"location": "https://other.test/"})
    with pytest.raises(http.HttpToolError, match="other.test"):
        await http.send(HttpToolConfig(url="https://a.test/"), {}, {}, allowed_hosts=None)


def test_pick_and_infer_schema():
    body = {"data": {"items": [{"name": "x", "min": 3, "late": False}]}}
    assert http.pick(body, "data.items.0.name") == "x"
    with pytest.raises(http.HttpToolError, match="no 'nope'"):
        http.pick(body, "data.nope")
    assert http.infer_schema(http.pick(body, "data.items")) == {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "min": {"type": "integer"},
                "late": {"type": "boolean"},
            },
        },
    }


async def test_http_tool_runs_with_defaults_and_marks_the_connection_ok(db, server):
    conn, ns = await _metro(db)
    await connections.set_status(db, conn.id, "error", error="earlier")
    await tool_service.create(db, _trains_tool(ns, conn))
    server.reply = httpx2.Response(200, json={"Trains": [{"Min": "3", "echo": KEY}]})

    out = await executor.call_tool(db, "metro_next_trains", {})

    assert out == [{"Min": "3", "echo": "***"}]
    assert server.requests[0].url.path == "/predictions/A01"
    assert "limit" not in server.requests[0].url.params
    updated = await connections.get(db, conn.id)
    assert (updated.status, updated.last_error) == ("connected", None)


async def test_rejected_key_marks_the_connection_and_is_scrubbed(db, server):
    conn, ns = await _metro(db)
    await tool_service.create(db, _trains_tool(ns, conn))
    server.reply = httpx2.Response(401, text=f"bad key {KEY}")

    with pytest.raises(executor.ToolError) as err:
        await executor.call_tool(db, "metro_next_trains", {})

    assert KEY not in str(err.value) and "HTTP 401" in str(err.value)
    assert "Connections page" in str(err.value)
    assert (await connections.get(db, conn.id)).status == "needs_reauth"


# --- validation --------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"config": {"url": "https://api.metro.test/{nope}"}, "secrets": []}, "aren't properties"),
        ({"config": {"url": "https://api.metro.test/{secret:other}"}}, "aren't listed"),
        ({"config": {"url": "https://api.metro.test/x"}}, "never used"),
        ({"config": {"url": "https://evil.test/{secret:metro_api_key}"}}, "may only be sent to"),
        ({"config": {"url": "https://{station}.test/{secret:metro_api_key}"}}, "host"),
        ({"connection_id": None}, "needs a connection"),
    ],
)
async def test_bad_definitions_are_rejected(db, overrides, message):
    conn, ns = await _metro(db)
    with pytest.raises(InvalidTool, match=message):
        await tool_service.create(db, _trains_tool(ns, conn, **overrides))


async def test_a_tool_in_use_cant_be_deleted(db):
    from app.db import automations
    from app.models import AutomationCreate
    from app.services.errors import ToolInUse

    conn, ns = await _metro(db)
    tool = await tool_service.create(db, _trains_tool(ns, conn))
    await automations.create(
        db,
        AutomationCreate(
            name="trains", schedule={"kind": "manual"}, tool=tool.name, output_key="metro.trains"
        ),
    )
    with pytest.raises(ToolInUse):
        await tool_service.delete(db, tool.id)


# --- the agent ---------------------------------------------------------------------


REQUEST_KEY = {
    "service": "Metro",
    "provider": "metro",
    "secret_name": "metro_api_key",
    "hosts": ["API.metro.test"],
    "instructions": "Sign up and copy the primary key.",
}


async def _manager_turn(db, llm, answer):
    """A real TurnManager turn; `answer(manager, thread_id, request)` responds to the card."""
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openai", display_name="OpenAI")
    )
    await secrets.set(db, conn.id, "openai_api_key", "sk-test")
    original = agent_turns.get_provider
    agent_turns.get_provider = lambda name, *, api_key, model: llm
    manager = agent_turns.TurnManager(db, Settings(), runner=Runner(db))
    try:
        thread = await threads.create(db, ThreadCreate())
        events = []
        async for event in await manager.start(thread.id, "show my next train"):
            events.append(event)
            if event["type"] == "user_request":
                assert manager.pending_request(thread.id).id == event["request"]["id"]
                await answer(manager, thread.id, event["request"])
        return thread, events
    finally:
        agent_turns.get_provider = original
        await manager.shutdown()


async def test_agent_connects_an_api_key_service(db, server):
    server.reply = httpx2.Response(200, json={"Trains": [{"Min": "4", "Line": "RD"}]})
    # Made ahead so the script knows its id; request_api_key reuses it.
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="metro", display_name="Metro")
    )
    request = {
        "url": "https://api.metro.test/predictions/{station}",
        "headers": {"api_key": "{secret:metro_api_key}"},
        "response_path": "Trains",
    }
    llm = FakeLLM(
        call("load_skill", {"name": "integrations"}, "c1"),
        call("request_api_key", REQUEST_KEY, "c2"),
        call(
            "try_http_request",
            request
            | {"inputs": {"station": "A01"}, "connection_id": conn.id, "secrets": ["metro_api_key"]},
            "c3",
        ),
        call(
            "create_http_tool",
            {
                "name": "metro_next_trains",
                "description": "Next trains.",
                "namespace": "metro",
                "namespace_description": "DC Metro trains.",
                "input_schema": {
                    "type": "object",
                    "properties": {"station": {"type": "string", "default": "A01"}},
                },
                "connection_id": conn.id,
                "secrets": ["metro_api_key"],
                "config": request,
            },
            "c4",
        ),
        call("test_tool", {"name": "metro_next_trains", "inputs": {}}, "c5"),
        text("Connected."),
    )

    async def answer(manager, thread_id, request):
        assert request["kind"] == "secret"
        assert request["hosts"] == ["api.metro.test"] and not request["has_value"]
        with pytest.raises(UserRequestError):
            await manager.answer_request(thread_id, request["id"], None)
        await manager.answer_request(thread_id, request["id"], KEY)

    thread, events = await _manager_turn(db, llm, answer)

    results = {e["call_id"]: e for e in events if e["type"] == "tool_result"}
    assert all(r["ok"] for r in results.values()), results
    assert json.loads(results["c2"]["output"])["result"] == "saved"
    tried = json.loads(results["c3"]["output"])
    assert tried["status"] == 200 and tried["output_schema"]["type"] == "array"
    assert '"Min": "4"' in json.loads(results["c5"]["output"])["output"]
    assert ("user_request_closed", "saved") in [
        (e["type"], e.get("result")) for e in events
    ]
    # The key never entered the thread.
    stored = json.dumps([i.item for i in await threads.list_items(db, thread.id)])
    assert KEY not in stored
    conn = await connections.get(db, conn.id)
    assert conn.allowed_hosts == ["api.metro.test"] and conn.secret_names == ["metro_api_key"]
    # Hosted web search comes with the skill.
    assert {"type": "web_search"} in llm.calls[1]["tools"]


async def test_cancelled_key_request_and_stored_key_skip(db):
    llm = FakeLLM(
        call("load_skill", {"name": "integrations"}, "c1"),
        call("request_api_key", REQUEST_KEY, "c2"),
        text("Okay."),
    )

    async def cancel(manager, thread_id, request):
        manager.cancel_request(thread_id, request["id"])

    _, events = await _manager_turn(db, llm, cancel)
    (result,) = [e for e in events if e.get("call_id") == "c2" and e["type"] == "tool_result"]
    assert json.loads(result["output"])["result"] == "cancelled"

    # With the key stored and its host approved, no card is shown.
    conn = await connections.get_by_provider(db, "metro")
    await connections.set_allowed_hosts(db, conn.id, ["api.metro.test"])
    await secrets.set(db, conn.id, "metro_api_key", KEY)
    llm = FakeLLM(call("request_api_key", REQUEST_KEY, "c3"), text("Already."))
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    events = []

    async def emit(e):
        events.append(e)

    async def never(request):
        raise AssertionError("asked")

    from app.agent.tools.integrations import INTEGRATION_TOOLS

    await run_turn(
        db=db, llm=llm, thread_id=thread.id, turn_id=turn.id, message="go",
        tools=INTEGRATION_TOOLS, ctx=ToolContext(db=db, runner=None, ask_user=never),
        emit=emit, max_steps=3,
    )
    (result,) = [e for e in events if e["type"] == "tool_result"]
    assert json.loads(result["output"])["result"] == "already_set"


async def test_undo_removes_the_tool_and_its_new_namespace(db):
    conn, _ = await _metro(db)
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    from app.agent.tools.integrations import INTEGRATION_TOOLS

    create = next(t for t in INTEGRATION_TOOLS if t.name == "create_http_tool")
    ok, output = await create.call(
        ToolContext(db=db, runner=None, journal=Journal(db, turn.id)),
        json.dumps(
            {
                "name": "bus_times",
                "description": "Bus times.",
                "namespace": "bus",
                "namespace_description": "City buses.",
                "input_schema": {"type": "object", "properties": {}},
                "config": {"url": "https://bus.test/times"},
            }
        ),
    )
    assert ok, output

    result = await undo_turn(db, Runner(db), turn.id)

    assert [c.entity for c in result.undone] == ["tool", "namespace"]
    assert await tools.get_by_name(db, "bus_times") is None


def test_user_request_api(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as client:
        thread = client.post("/api/threads", json={}).json()
        resp = client.post(f"/api/threads/{thread['id']}/requests/nope", json={"value": "x"})
        assert resp.status_code == 409
        assert client.get(f"/api/threads/{thread['id']}").json()["pending_request"] is None
        conn = client.post(
            "/api/connections",
            json={"type": "api_key", "provider": "m", "display_name": "M", "allowed_hosts": ["Bad Host"]},
        )
        assert conn.status_code == 422


async def test_a_rejected_trial_asks_to_replace_the_key(db, server):
    conn, _ = await _metro(db)
    server.reply = httpx2.Response(401, json={"message": "Access denied"})
    response = await executor.try_http(
        db,
        HttpToolConfig(url="https://api.metro.test/x", headers={"api_key": "{secret:metro_api_key}"}),
        {},
        connection_id=conn.id,
        secret_names=["metro_api_key"],
    )
    assert response.status == 401
    assert (await connections.get(db, conn.id)).status == "needs_reauth"

    asked = []

    async def ask(request):
        asked.append(request)
        return "cancelled"

    from app.agent.tools.integrations import INTEGRATION_TOOLS

    request_key = next(t for t in INTEGRATION_TOOLS if t.name == "request_api_key")
    ok, _ = await request_key.call(
        ToolContext(db=db, runner=None, ask_user=ask),
        json.dumps(REQUEST_KEY | {"hosts": ["api.metro.test"]}),
    )
    assert ok and asked[0].replacing and not asked[0].has_value
