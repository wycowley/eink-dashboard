import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.agent import turns as agent_turns
from app.agent.loop import INTERRUPTED, close_dangling_calls, run_turn
from app.agent.tools import AgentTool, ToolContext
from app.agent.turns import BASE_TOOLS
from app.agent.user_tools import load_user_tools
from app.config import ModelPrice, Settings
from app.db import agent_changes, automations, connections, llm_calls, secrets, state, threads, tools
from app.llm import usage
from app.llm.client import LLMResponse
from app.llm.usage import Caller, Usage
from app.main import create_app
from app.models import AutomationCreate, ConnectionCreate, ThreadCreate, WidgetCreate
from app.models.common import Model
from app.runtime import executor
from app.runtime.scheduler import Runner
from app.services.journal import Journal
from app.services import widgets as widget_service
from app.tools import base as tool_registry


def text(content):
    return LLMResponse(
        items=[{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": content}]}],
        text=content,
    )


def call(name, arguments, call_id="c1"):
    return LLMResponse(
        items=[{"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(arguments)}]
    )


class FakeLLM:
    """Replays scripted responses and reports usage like a real provider."""

    def __init__(self, *responses, usage_per_call=Usage(input_tokens=100, output_tokens=10)):
        self.responses = list(responses)
        self.calls = []
        self.usage_per_call = usage_per_call

    async def respond(self, *, instructions, input, tools, on_text=None, on_item=None):
        self.calls.append({"instructions": instructions, "input": input, "tools": tools})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            await usage.report("fake-model", Usage(), 1, type(response).__name__)
            raise response
        if on_item:
            for item in response.items:
                if item.get("type") != "message":
                    await on_item(item, False)
                    await on_item(item, True)
        if response.text and on_text:
            await on_text(response.text)
        await usage.report("fake-model", self.usage_per_call, 1)
        return response


class EchoInput(Model):
    word: str


async def _echo(ctx, data):
    return {"echo": data.word}


async def _boom(ctx, data):
    raise RuntimeError("kaput")


ECHO = AgentTool("echo", "Echo a word.", EchoInput, _echo)
BOOM = AgentTool("boom", "Always fails.", EchoInput, _boom)


async def _turn(db, llm, message="hi", tools=(ECHO, BOOM), max_steps=5, thread=None):
    thread = thread or await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    events = []

    async def emit(event):
        events.append(event)

    await run_turn(
        db=db,
        llm=llm,
        thread_id=thread.id,
        turn_id=turn.id,
        message=message,
        tools=list(tools),
        ctx=ToolContext(db=db, runner=None),
        emit=emit,
        max_steps=max_steps,
    )
    return thread, events


async def _items(db, thread):
    return [i.item for i in await threads.list_items(db, thread.id)]


# --- the loop ------------------------------------------------------------------


async def test_plain_answer(db):
    llm = FakeLLM(text("Hello!"))
    thread, events = await _turn(db, llm)

    assert events == [{"type": "text", "delta": "Hello!"}]
    items = await _items(db, thread)
    assert items[0] == {"role": "user", "content": "hi"}
    assert items[1]["type"] == "message"
    assert llm.calls[0]["input"] == [{"role": "user", "content": "hi"}]
    assert [t["name"] for t in llm.calls[0]["tools"]] == ["echo", "boom"]


async def test_tool_call_result_goes_back_to_the_model(db):
    llm = FakeLLM(call("echo", {"word": "hey"}), text("It said hey."))
    thread, events = await _turn(db, llm)

    assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]
    assert events[1] == {"type": "tool_result", "call_id": "c1", "ok": True, "output": '{"echo": "hey"}'}
    assert llm.calls[1]["input"][-1] == {
        "type": "function_call_output",
        "call_id": "c1",
        "output": '{"echo": "hey"}',
    }
    assert [i.get("type", i.get("role")) for i in await _items(db, thread)] == [
        "user",
        "function_call",
        "function_call_output",
        "message",
    ]


async def test_web_search_shows_before_the_text_that_follows_it(db):
    search = {"type": "web_search_call", "id": "ws1", "status": "completed", "action": {"query": "news"}}
    answer = text("Here is the news.")
    llm = FakeLLM(LLMResponse(items=[search, *answer.items], text=answer.text))
    _, events = await _turn(db, llm)

    assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]
    assert events[0]["name"] == "web_search"
    assert events[1]["arguments"] == '{"query": "news"}'


async def test_tool_errors_are_returned_not_raised(db):
    llm = FakeLLM(
        call("echo", {"wrong": 1}, "c1"),
        call("boom", {"word": "x"}, "c2"),
        call("nope", {}, "c3"),
        text("Sorry."),
    )
    _, events = await _turn(db, llm)

    results = [e for e in events if e["type"] == "tool_result"]
    assert [r["ok"] for r in results] == [False, False, False]
    assert "invalid arguments" in results[0]["output"] and "word" in results[0]["output"]
    assert results[1]["output"] == "RuntimeError: kaput"
    assert results[2]["output"] == "no tool named 'nope'"


async def test_step_limit_ends_with_a_message(db):
    llm = FakeLLM(call("echo", {"word": "a"}, "c1"), call("echo", {"word": "b"}, "c2"), text("Ran out."))
    thread, events = await _turn(db, llm, max_steps=2)

    assert events[-1] == {"type": "text", "delta": "Ran out."}
    assert llm.calls[2]["tools"] == []
    assert "used all the steps" in llm.calls[2]["instructions"]
    # Every call has its output, so the thread can continue.
    assert close_dangling_calls(await _items(db, thread)) == await _items(db, thread)


async def test_next_turn_sees_the_whole_thread(db):
    thread, _ = await _turn(db, FakeLLM(text("First.")), message="one")
    llm = FakeLLM(text("Second."))
    await _turn(db, llm, message="two", thread=thread)

    sent = llm.calls[0]["input"]
    assert [i.get("role") for i in sent] == ["user", "assistant", "user"]
    assert sent[2]["content"] == "two"


def test_dangling_calls_get_an_output():
    items = [
        {"role": "user", "content": "hi"},
        {"type": "function_call", "call_id": "a", "name": "echo", "arguments": "{}"},
        {"type": "function_call", "call_id": "b", "name": "echo", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "b", "output": "ok"},
    ]
    closed = close_dangling_calls(items)
    assert closed[2] == {"type": "function_call_output", "call_id": "a", "output": INTERRUPTED}
    assert len(closed) == 5


async def test_read_state_tool(db):
    await state.write(db, "weather.today", {"temp": 61}, source="user")
    await state.write(db, "email.latest", [], source="user")
    read_state = next(t for t in BASE_TOOLS if t.name == "read_state")

    ok, output = await read_state.call(ToolContext(db=db, runner=None), '{"prefix": "weather."}')

    assert ok
    assert [(e["key"], e["value"]) for e in json.loads(output)] == [("weather.today", {"temp": 61})]

    ok, output = await read_state.call(ToolContext(db=db, runner=None), "{}")

    assert ok
    assert sorted(e["key"] for e in json.loads(output)) == ["email.latest", "weather.today"]
    assert all("value" not in e for e in json.loads(output))


# --- user tools ----------------------------------------------------------------


class FakeWeather:
    name = "weather"

    def __init__(self):
        self.calls = []

    async def run(self, inputs, secrets):
        self.calls.append((inputs, secrets))
        if inputs.get("location") == "Nowhere":
            raise RuntimeError(f"city not found (key {secrets['weather_api_key']})")
        return {"temperature": 61, "location_name": inputs["location"]}


@pytest.fixture
async def weather(db, monkeypatch):
    fake = FakeWeather()
    monkeypatch.setattr(tool_registry, "get", lambda name: fake if name == "weather" else None)
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openweather", display_name="Weather")
    )
    await secrets.set(db, conn.id, "weather_api_key", "wx-secret")
    await tools.set_connection(db, "weather", conn.id)
    return fake


async def test_user_tools_are_deferred_namespaces_with_tool_search(db):
    user_tools = await load_user_tools(db, timeout=5)

    assert [s["type"] for s in user_tools.definitions] == ["namespace"] * 3 + ["tool_search"]
    assert [s["name"] for s in user_tools.definitions[:3]] == ["gmail", "rss", "weather"]
    namespace = user_tools.definitions[2]
    assert namespace["name"] == "weather" and namespace["description"]
    (function,) = namespace["tools"]
    assert function["name"] == "weather" and function["defer_loading"] is True
    assert "location" in function["parameters"]["properties"]
    # What it returns rides in the description.
    assert "\nReturns: location_name (string), temperature (number)" in function["description"]
    # Automation-only tools aren't exposed directly in chat.
    assert not user_tools.has("llm_transform") and not user_tools.has("panel_image")


async def test_no_tool_search_without_user_tools(db):
    await db.execute("DELETE FROM tools")
    assert (await load_user_tools(db, timeout=5)).definitions == []


async def test_agent_calls_a_user_tool_with_its_secrets(db, weather):
    user_call = call("weather", {"location": "Provo"})
    user_call.items[0]["namespace"] = "weather"
    llm = FakeLLM(user_call, text("61 degrees in Provo."))
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    events = []

    async def emit(event):
        events.append(event)

    await run_turn(
        db=db,
        llm=llm,
        thread_id=thread.id,
        turn_id=turn.id,
        message="weather?",
        tools=[ECHO],
        ctx=ToolContext(db=db, runner=None),
        emit=emit,
        max_steps=5,
        user_tools=await load_user_tools(db, timeout=5),
    )

    assert [t["type"] for t in llm.calls[0]["tools"]] == ["function"] + ["namespace"] * 3 + ["tool_search"]
    assert weather.calls == [({"location": "Provo"}, {"weather_api_key": "wx-secret"})]
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["ok"] and json.loads(result["output"])["temperature"] == 61
    assert "wx-secret" not in json.dumps(await _items(db, thread))


async def test_user_tool_errors_are_scrubbed(db, weather):
    user_tools = await load_user_tools(db, timeout=5)

    ok, output = await user_tools.call("weather", '{"location": "Nowhere"}')
    assert not ok and "city not found" in output and "wx-secret" not in output

    assert await user_tools.call("weather", "not json") == (False, "invalid arguments: not valid JSON")
    assert await user_tools.call("weather", "[1]") == (
        False,
        "invalid arguments: expected a JSON object",
    )


async def test_user_tool_without_a_connection_explains_itself(db):
    user_tools = await load_user_tools(db, timeout=5)
    ok, output = await user_tools.call("weather", '{"location": "Provo"}')
    assert not ok and "no connection" in output


async def test_user_tool_times_out(db, weather, monkeypatch):
    async def slow(inputs, secrets):
        await asyncio.sleep(1)

    monkeypatch.setattr(weather, "run", slow)
    user_tools = await load_user_tools(db, timeout=0.01)
    assert await user_tools.call("weather", '{"location": "Provo"}') == (False, "timed out after 0.01s")


async def test_agent_tool_wins_over_a_user_tool_of_the_same_name(db, weather):
    shadow = AgentTool("weather", "Agent's own.", EchoInput, _echo)
    llm = FakeLLM(call("weather", {"word": "mine"}), text("ok"))
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)

    async def emit(event):
        pass

    await run_turn(
        db=db, llm=llm, thread_id=thread.id, turn_id=turn.id, message="x", tools=[shadow],
        ctx=ToolContext(db=db, runner=None), emit=emit, max_steps=5,
        user_tools=await load_user_tools(db, timeout=5),
    )

    assert weather.calls == []
    assert llm.calls[1]["input"][-1]["output"] == '{"echo": "mine"}'


# --- usage ---------------------------------------------------------------------


@pytest.fixture
async def recorded(db):
    prices = {"fake-model": ModelPrice(input=2.0, cached_input=0.5, output=10.0)}
    usage.configure(db, prices)
    yield db
    usage.configure(None, {})


def test_cost():
    used = Usage(input_tokens=1_000_000, cached_input_tokens=400_000, output_tokens=100_000)
    assert usage.cost_usd(used, ModelPrice(input=2.0, cached_input=0.5, output=10.0)) == pytest.approx(
        0.6 * 2.0 + 0.4 * 0.5 + 0.1 * 10.0
    )
    assert usage.cost_usd(used, ModelPrice(input=2.0, output=10.0)) == pytest.approx(3.0)
    assert usage.cost_usd(used, None) is None


async def test_calls_are_recorded_with_their_caller(recorded):
    db = recorded
    with usage.calling_as(Caller("agent", thread_id="t1", turn_id="u1")):
        await usage.report("fake-model", Usage(input_tokens=1000, output_tokens=100), 12)
        await usage.report("unpriced-model", Usage(input_tokens=50, output_tokens=5), 3)
    await usage.report("fake-model", Usage(), 5, "RateLimitError")

    thread = await llm_calls.thread_totals(db, "t1")
    assert (thread.calls, thread.input_tokens, thread.output_tokens) == (2, 1050, 105)
    assert thread.cost_usd == pytest.approx(0.003)
    assert thread.unpriced_calls == 1
    assert list(await llm_calls.turn_totals(db, "t1")) == ["u1"]
    assert await llm_calls.context_tokens(db, "t1") == 55

    by_day = {d.source: d for d in await llm_calls.by_day(db, days=1)}
    assert by_day["agent"].calls == 2 and by_day["other"].calls == 1
    assert (await llm_calls.totals(db, days=1)).calls == 3


async def test_a_failed_write_does_not_fail_the_call():
    usage.configure(object(), {})  # not a database: the write raises
    try:
        await usage.report("fake-model", Usage(), 1)
    finally:
        usage.configure(None, {})


async def test_automation_llm_calls_are_attributed(recorded, monkeypatch):
    db = recorded

    class Chatty:
        name = "weather"

        async def run(self, inputs, secrets):
            await usage.report("fake-model", Usage(input_tokens=10, output_tokens=1), 1)
            return {"ok": True}

    monkeypatch.setattr(tool_registry, "get", lambda name: Chatty())

    async def no_connection(db, tool):
        return None

    monkeypatch.setattr(executor, "_connection", no_connection)
    automation = await automations.create(
        db,
        AutomationCreate(name="chatty", schedule={"kind": "manual"}, tool="weather", output_key="w"),
    )

    result = await executor.run_automation(db, automation)

    assert result.status == "ok"
    (row,) = await llm_calls.by_automation(db, days=1)
    assert (row.automation_id, row.automation_name, row.calls) == (automation.id, "chatty", 1)
    assert (await llm_calls.by_day(db, days=1))[0].source == "automation"


# --- the API -------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        scheduler_enabled=False,
        agent_context_nudge_tokens=200,
        llm_prices={"fake-model": ModelPrice(input=1.0, output=1.0)},
    )
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def fake_llm(monkeypatch):
    def install(*responses):
        llm = FakeLLM(*responses)
        monkeypatch.setattr(agent_turns, "get_provider", lambda name, *, api_key, model: llm)
        return llm

    return install


def _add_openai_key(client):
    conn = client.post(
        "/api/connections", json={"type": "api_key", "provider": "openai", "display_name": "OpenAI"}
    ).json()
    resp = client.put(f"/api/connections/{conn['id']}/secrets/openai_api_key", json={"value": "sk-test"})
    assert resp.status_code < 300, resp.text


def _events(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def test_turn_needs_an_api_key(client, fake_llm):
    fake_llm(text("unused"))
    thread = client.post("/api/threads", json={}).json()
    resp = client.post(f"/api/threads/{thread['id']}/turns", json={"message": "hi"})
    assert resp.status_code == 409
    assert "openai_api_key" in resp.json()["detail"]
    assert client.get(f"/api/threads/{thread['id']}").json()["turns"] == []


def test_turn_streams_and_is_stored(client, fake_llm):
    fake_llm(call("read_state", {}), text("Nothing on the dashboard yet."))
    _add_openai_key(client)
    thread = client.post("/api/threads", json={}).json()
    assert thread["title"] == ""

    events = _events(
        client.post(f"/api/threads/{thread['id']}/turns", json={"message": "What's   on my dashboard?"})
    )

    assert [e["type"] for e in events] == [
        "turn_started",
        "tool_call",
        "tool_result",
        "text",
        "turn_finished",
    ]
    finished = events[-1]
    assert finished["status"] == "completed" and finished["error"] is None
    assert finished["usage"]["calls"] == 2
    assert finished["usage"]["cost_usd"] == pytest.approx(220 / 1_000_000)

    detail = client.get(f"/api/threads/{thread['id']}").json()
    assert detail["title"] == "What's on my dashboard?"
    assert len(detail["items"]) == 4
    assert detail["turns"][0]["status"] == "completed"
    assert detail["turns"][0]["usage"]["input_tokens"] == 200
    assert detail["usage"]["calls"] == 2
    assert detail["context_tokens"] == 110
    assert detail["suggest_new_thread"] is False

    usage_summary = client.get("/api/usage").json()
    assert usage_summary["totals"]["calls"] == 2
    assert usage_summary["by_day"][0]["source"] == "agent"

    assert client.get("/api/threads").json()[0]["id"] == thread["id"]
    assert client.delete(f"/api/threads/{thread['id']}").status_code == 204
    assert client.get(f"/api/threads/{thread['id']}").status_code == 404
    # Usage outlives the thread.
    assert client.get("/api/usage").json()["totals"]["calls"] == 2


def test_long_thread_suggests_a_new_one(client, fake_llm):
    llm = fake_llm(text("ok"))
    llm.usage_per_call = Usage(input_tokens=190, output_tokens=10)
    _add_openai_key(client)
    thread = client.post("/api/threads", json={"title": "Chat"}).json()
    client.post(f"/api/threads/{thread['id']}/turns", json={"message": "hi"})

    detail = client.get(f"/api/threads/{thread['id']}").json()
    assert detail["title"] == "Chat"
    assert detail["context_tokens"] == 200 and detail["suggest_new_thread"] is True


def test_failed_turn_is_recorded_with_a_scrubbed_error(client, fake_llm):
    fake_llm(RuntimeError("bad key sk-test"))
    _add_openai_key(client)
    thread = client.post("/api/threads", json={}).json()

    events = _events(client.post(f"/api/threads/{thread['id']}/turns", json={"message": "hi"}))

    assert events[-1]["status"] == "failed"
    assert events[-1]["error"] == "RuntimeError: bad key ***"
    detail = client.get(f"/api/threads/{thread['id']}").json()
    assert detail["turns"][0]["status"] == "failed"
    # The user's message is kept.
    assert detail["items"][0]["item"] == {"role": "user", "content": "hi"}


class MakeWidgetInput(Model):
    name: str


async def _make_widget(ctx, data):
    widget = await widget_service.create(
        ctx.db, WidgetCreate(name=data.name, template="<p></p>"), journal=ctx.journal
    )
    return widget.id


MAKE_WIDGET = AgentTool(
    name="make_widget", description="Make a widget.", input_model=MakeWidgetInput,
    handler=_make_widget,
)


def test_turn_changes_are_listed_and_undone(client, fake_llm, monkeypatch):
    monkeypatch.setattr(agent_turns, "BASE_TOOLS", [*BASE_TOOLS, MAKE_WIDGET])
    fake_llm(call("make_widget", {"name": "clock"}), text("Made a clock."))
    _add_openai_key(client)
    thread = client.post("/api/threads", json={}).json()

    events = _events(client.post(f"/api/threads/{thread['id']}/turns", json={"message": "clock"}))
    finished = events[-1]
    [change] = finished["changes"]
    assert (change["entity"], change["kind"], change["after"]["name"]) == ("widget", "created", "clock")
    turn_url = f"/api/threads/{thread['id']}/turns/{finished['turn_id']}"
    assert client.get(turn_url + "/changes").json() == [change]
    detail_url = f"/api/threads/{thread['id']}"
    assert client.get(detail_url).json()["turns"][0]["changes"] == 1

    result = client.post(turn_url + "/undo").json()
    assert [c["entity_id"] for c in result["undone"]] == [change["entity_id"]]
    assert result["skipped"] == []
    assert client.get(f"/api/widgets/{change['entity_id']}").status_code == 404
    assert client.get(turn_url + "/changes").json()[0]["undone_at"] is not None
    assert client.get(detail_url).json()["turns"][0]["changes"] == 0


def test_recent_threads(client, fake_llm):
    fake_llm(text("a"), text("b"), text("c"))
    _add_openai_key(client)
    ids = []
    for message in ["first", "second", "third"]:
        thread = client.post("/api/threads", json={}).json()
        client.post(f"/api/threads/{thread['id']}/turns", json={"message": message})
        ids.append(thread["id"])
    client.post("/api/threads", json={})  # never sent a message

    recent = client.get("/api/threads", params={"days": 30, "limit": 2}).json()
    assert [t["id"] for t in recent] == [ids[2], ids[1]]
    more = client.get("/api/threads", params={"days": 30, "limit": 2, "offset": 2}).json()
    assert [t["id"] for t in more] == [ids[0]]
    assert len(client.get("/api/threads").json()) == 4


def test_undo_needs_a_turn_of_that_thread(client):
    a = client.post("/api/threads", json={}).json()
    b = client.post("/api/threads", json={}).json()
    turn = client.portal.call(threads.start_turn, client.app.state.db, a["id"])

    assert client.post(f"/api/threads/{a['id']}/turns/nope/undo").status_code == 404
    assert client.post(f"/api/threads/{b['id']}/turns/{turn.id}/undo").status_code == 404
    assert client.get(f"/api/threads/{b['id']}/turns/{turn.id}/changes").status_code == 404
    assert client.post(f"/api/threads/{a['id']}/turns/{turn.id}/undo").json() == {
        "undone": [], "skipped": []
    }


def test_unknown_thread(client):
    assert client.get("/api/threads/nope").status_code == 404
    assert client.post("/api/threads/nope/turns", json={"message": "hi"}).status_code == 404
    assert client.post("/api/threads/nope/stop").status_code == 404


async def test_one_turn_at_a_time_and_stop(db):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openai", display_name="OpenAI")
    )
    await secrets.set(db, conn.id, "openai_api_key", "sk-test")
    release = asyncio.Event()

    class SlowLLM:
        async def respond(self, **_):
            await release.wait()
            return text("done")

    original = agent_turns.get_provider
    agent_turns.get_provider = lambda name, *, api_key, model: SlowLLM()
    try:
        manager = agent_turns.TurnManager(db, Settings(), runner=None)
        thread = await threads.create(db, ThreadCreate())
        stream = await manager.start(thread.id, "hi")
        assert (await anext(stream))["type"] == "turn_started"

        with pytest.raises(agent_turns.TurnInProgress):
            await manager.start(thread.id, "again")

        assert manager.stop(thread.id)
        finished = [e async for e in stream][-1]
        assert (finished["type"], finished["status"]) == ("turn_finished", "cancelled")
        assert not manager.is_running(thread.id)
        assert (await threads.list_turns(db, thread.id))[0].status == "cancelled"
    finally:
        agent_turns.get_provider = original
        await manager.shutdown()


async def test_restart_fails_interrupted_turns(db):
    thread = await threads.create(db, ThreadCreate())
    await threads.start_turn(db, thread.id)
    assert await threads.fail_running_turns(db, "interrupted by a restart") == 1
    (turn,) = await threads.list_turns(db, thread.id)
    assert (turn.status, turn.error) == ("failed", "interrupted by a restart")


# --- the OpenAI provider ---------------------------------------------------------


async def test_openai_respond_streams_and_reports_usage(recorded, monkeypatch):
    from types import SimpleNamespace as NS

    from openai.types.responses import ResponseFunctionToolCall

    from app.llm import client as llm_client

    final = NS(
        output=[
            ResponseFunctionToolCall(
                type="function_call", id="fc_1", call_id="c1", name="read_state", arguments="{}"
            )
        ],
        output_text="",
        usage=NS(
            input_tokens=1000,
            input_tokens_details=NS(cached_tokens=400),
            output_tokens=100,
            output_tokens_details=NS(reasoning_tokens=60),
        ),
    )
    sent = {}

    class FakeOpenAI:
        def __init__(self, api_key):
            self.responses = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def create(self, **params):
            sent.update(params)

            async def events():
                yield NS(type="response.output_text.delta", delta="Let me ")
                yield NS(type="response.output_text.delta", delta="check.")
                yield NS(type="response.completed", response=final)

            return events()

    monkeypatch.setattr(llm_client, "AsyncOpenAI", FakeOpenAI)
    deltas = []

    async def on_text(delta):
        deltas.append(delta)

    provider = llm_client.get_provider("openai", api_key="sk-test", model="fake-model")
    with usage.calling_as(Caller("agent", thread_id="t1", turn_id="u1")):
        response = await provider.respond(
            instructions="Be brief.",
            input=[{"role": "user", "content": "hi"}],
            tools=[BASE_TOOLS[0].definition()],
            on_text=on_text,
        )

    assert deltas == ["Let me ", "check."]
    assert response.items == [
        {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "read_state", "arguments": "{}"}
    ]
    assert response.usage == Usage(1000, 400, 100, 60)
    assert sent["store"] is False and sent["stream"] is True
    assert sent["include"] == ["reasoning.encrypted_content"]
    assert sent["tools"][0]["name"] == "read_state"

    totals = await llm_calls.thread_totals(recorded, "t1")
    assert (totals.calls, totals.cached_input_tokens, totals.reasoning_tokens) == (1, 400, 60)
    assert totals.cost_usd == pytest.approx((600 * 2.0 + 400 * 0.5 + 100 * 10.0) / 1_000_000)


async def test_openai_failed_response_is_an_error_and_still_recorded(recorded, monkeypatch):
    from types import SimpleNamespace as NS

    from app.llm import client as llm_client

    class FakeOpenAI:
        def __init__(self, api_key):
            self.responses = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def create(self, **params):
            async def events():
                yield NS(
                    type="response.failed",
                    response=NS(usage=None, error=NS(message="server overloaded")),
                )

            return events()

    monkeypatch.setattr(llm_client, "AsyncOpenAI", FakeOpenAI)
    provider = llm_client.get_provider("openai", api_key="sk-test", model="fake-model")

    with pytest.raises(llm_client.LLMError, match="server overloaded"):
        await provider.respond(instructions="x", input=[], tools=[])

    by_day = await llm_calls.by_day(recorded, days=1)
    assert by_day[0].calls == 1


# --- skills and the automations skill ------------------------------------------


def _names(llm_call):
    return [t["name"] for t in llm_call["tools"] if t["type"] == "function"]


async def _skill_turn(db, llm, thread=None):
    """A turn with the real base tools, a runner and a journal."""
    runner = Runner(db)
    thread = thread or await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    events = []

    async def emit(event):
        events.append(event)

    await run_turn(
        db=db, llm=llm, thread_id=thread.id, turn_id=turn.id, message="go",
        tools=BASE_TOOLS, ctx=ToolContext(db=db, runner=runner, journal=Journal(db, turn.id)),
        emit=emit, max_steps=10,
    )
    await runner.drain()
    return thread, turn, [e for e in events if e["type"] == "tool_result"]


WEATHER_AUTOMATION = {
    "name": "Weather",
    "schedule": {"kind": "interval", "every_seconds": 1800},
    "tool": "weather",
    "inputs": {"location": "Provo"},
    "output_key": "weather.today",
}


async def test_skill_tools_are_locked_until_loaded(db):
    llm = FakeLLM(
        call("create_automation", WEATHER_AUTOMATION, "c1"),
        call("load_skill", {"name": "automations"}, "c2"),
        text("Ready."),
    )
    thread, _, results = await _skill_turn(db, llm)

    assert (results[0]["ok"], results[0]["output"]) == (False, "no tool named 'create_automation'")
    assert results[1]["ok"] and "llm_transform" in results[1]["output"]
    assert _names(llm.calls[1]) == ["read_state", "run_code", "load_skill"]
    assert {"create_automation", "list_automations"} <= set(_names(llm.calls[2]))

    # Reopened later: still loaded.
    llm = FakeLLM(text("Hi again."))
    await _skill_turn(db, llm, thread=thread)
    assert "create_automation" in _names(llm.calls[0])


async def test_loaded_skills_are_named_and_not_reloaded(db):
    llm = FakeLLM(call("load_skill", {"name": "automations"}, "c1"), text("Ready."))
    thread, _, _ = await _skill_turn(db, llm)
    assert "Already loaded" not in llm.calls[0]["instructions"]
    assert "Already loaded in this thread" in llm.calls[1]["instructions"]

    llm = FakeLLM(call("load_skill", {"name": "automations"}, "c2"), text("Ok."))
    _, _, results = await _skill_turn(db, llm, thread=thread)
    assert "automations" in llm.calls[0]["instructions"].rsplit("Already loaded", 1)[1]
    assert results[0]["ok"] and "already loaded" in results[0]["output"]
    assert "llm_transform" not in results[0]["output"]


async def test_context_size_is_streamed(db):
    response = text("Hi.")
    response.usage = Usage(input_tokens=1200, output_tokens=30)
    _, events = await _turn(db, FakeLLM(response))
    assert {"type": "context", "tokens": 1230} in events


async def test_unknown_skill(db):
    llm = FakeLLM(call("load_skill", {"name": "cooking"}), text("Oops."))
    _, _, results = await _skill_turn(db, llm)
    assert not results[0]["ok"] and "automations" in results[0]["output"]
    assert "create_automation" not in _names(llm.calls[1])


async def test_agent_builds_runs_and_edits_an_automation(db, weather):
    llm = FakeLLM(
        call("load_skill", {"name": "automations"}, "c1"),
        call("create_automation", {**WEATHER_AUTOMATION, "description": "Provo forecast"}, "c3"),
        text("Created."),
    )
    thread, turn, results = await _skill_turn(db, llm)
    created = json.loads(results[1]["output"])
    # Enabled interval automations run right away on create and return state output.
    assert (created["last_run_status"], created["output_key"]) == ("ok", "weather.today")
    assert json.loads(created["value"])["location_name"] == "Provo"

    llm = FakeLLM(
        call("run_automation", {"id": created["id"]}, "c4"),
        call("update_automation", {"id": created["id"], "changes": {"enabled": False}}, "c5"),
        call("list_automations", {}, "c6"),
        text("Paused."),
    )
    _, turn2, results = await _skill_turn(db, llm, thread=thread)

    ran = json.loads(results[0]["output"])
    assert (ran["status"], ran["output_key"]) == ("ok", "weather.today")
    assert json.loads(ran["value"])["location_name"] == "Provo"
    updated = json.loads(results[1]["output"])
    assert (updated["enabled"], updated["id"]) == (False, created["id"])
    [listed] = json.loads(results[2]["output"])
    assert (listed["name"], listed["description"], listed["last_run_status"]) == (
        "Weather", "Provo forecast", "ok"
    )
    assert "inputs" not in listed

    assert [c.kind for c in await agent_changes.list_for_turn(db, turn.id)] == ["created"]
    assert [c.kind for c in await agent_changes.list_for_turn(db, turn2.id)] == ["changed"]


async def test_create_automation_run_now_and_schedule_defaults(db, weather):
    llm = FakeLLM(
        call("load_skill", {"name": "automations"}, "c1"),
        call(
            "create_automation",
            {**WEATHER_AUTOMATION, "name": "Skipped", "output_key": "weather.skip", "run_now": False},
            "c2",
        ),
        call(
            "create_automation",
            {
                **WEATHER_AUTOMATION,
                "name": "Manual",
                "output_key": "weather.manual",
                "schedule": {"kind": "manual"},
            },
            "c3",
        ),
        call(
            "create_automation",
            {
                **WEATHER_AUTOMATION,
                "name": "MissingWatch",
                "output_key": "weather.watch_missing",
                "schedule": {"kind": "on_change", "keys": ["missing.key"]},
            },
            "c4",
        ),
        text("Done."),
    )
    _, _, results = await _skill_turn(db, llm)
    for res in results[1:]:
        body = json.loads(res["output"])
        assert body["last_run_status"] is None and "value" not in body

    await state.set(db, "trigger.key", {"ok": True}, source="user")
    llm2 = FakeLLM(
        call("load_skill", {"name": "automations"}, "c1"),
        call(
            "create_automation",
            {
                **WEATHER_AUTOMATION,
                "name": "ReadyWatch",
                "output_key": "weather.watch_ready",
                "schedule": {"kind": "on_change", "keys": ["trigger.key"]},
            },
            "c2",
        ),
        text("Done."),
    )
    _, _, results2 = await _skill_turn(db, llm2)
    ready = json.loads(results2[1]["output"])
    assert (ready["last_run_status"], ready["output_key"]) == ("ok", "weather.watch_ready")
    assert json.loads(ready["value"])["location_name"] == "Provo"


async def test_agent_undoes_its_own_failed_attempt(db):
    # No weather connection, so the run fails.
    llm = FakeLLM(
        call("load_skill", {"name": "automations"}, "c1"),
        call("create_automation", WEATHER_AUTOMATION, "c2"),
        call("run_automation", {"id": "?"}, "c3"),
        call("undo_changes", {}, "c4"),
        text("That didn't work."),
    )

    async def respond(**kwargs):
        # Fill in the id the create call returned.
        if len(llm.responses) == 3:
            created = json.loads(kwargs["input"][-1]["output"])
            llm.responses[0] = call("run_automation", {"id": created["id"]}, "c3")
        return await FakeLLM.respond(llm, **kwargs)

    llm_with_id = type("LLM", (), {"respond": staticmethod(respond)})
    _, turn, results = await _skill_turn(db, llm_with_id)

    ran = json.loads(results[2]["output"])
    assert ran["status"] == "error" and "value" not in ran
    assert json.loads(results[3]["output"]) == {
        "undone": ["created automation 'Weather'"], "skipped": []
    }
    assert await automations.list_all(db) == []
    assert await agent_changes.list_for_turn(db, turn.id, include_undone=False) == []


async def test_automation_needs_an_existing_tool(db):
    llm = FakeLLM(
        call("load_skill", {"name": "automations"}, "c1"),
        call("create_automation", {**WEATHER_AUTOMATION, "tool": "wether"}, "c2"),
        text("Oops."),
    )
    _, _, results = await _skill_turn(db, llm)
    assert (results[1]["ok"], results[1]["output"]) == (False, "UnknownTool: no tool named 'wether'")
    assert await automations.list_all(db) == []


def test_api_rejects_an_automation_with_an_unknown_tool(client):
    resp = client.post("/api/automations", json={**WEATHER_AUTOMATION, "tool": "wether"})
    assert resp.status_code == 422


async def test_layout_skill_adds_its_tools(db):
    llm = FakeLLM(call("load_skill", {"name": "layout"}, "c1"), text("Ready."))
    _, _, results = await _skill_turn(db, llm)

    assert results[0]["ok"] and "800×480" in results[0]["output"]
    names = _names(llm.calls[1])
    assert {"view_screen", "create_widget", "place_widget", "undo_changes"} <= set(names)
    assert "create_automation" not in names and len(names) == len(set(names))
