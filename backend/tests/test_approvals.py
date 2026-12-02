"""Code tools only run as the user approved them."""

import httpx2
import pytest
from pydantic import ValidationError

from app.agent import turns as agent_turns
from app.agent.tools import AgentTool
from app.config import Settings
from app.db import approvals as approvals_db
from app.db import automations as automations_db
from app.db import connections, namespaces, secrets, threads, tools
from app.models import (
    AutomationCreate,
    CodeToolConfig,
    ConnectionCreate,
    ManualSchedule,
    NamespaceCreate,
    ToolTest,
    ThreadCreate,
    ToolCreate,
    ToolSnapshot,
)
from app.models.common import Model
from app.runtime import executor
from app.runtime.scheduler import Runner
from app.services import approvals, automations
from app.services import tools as tool_service
from app.services.errors import InvalidTool, UserRequestError
from app.services.journal import Journal
from app.services.undo import undo_turn
from app.tools.sandbox import runner as sandbox_runner
from app.tools.sandbox.fetch import Fetcher

from .test_agent import FakeLLM, call, text

SOURCE = "async def run(inputs, ctx):\n    return inputs['n'] + 1"
KEY = "k3y-s3cret"


@pytest.fixture
async def ns(db):
    return await namespaces.create(db, NamespaceCreate(name="mine", description="Mine."))


def _tool(ns, source=SOURCE, name="plus_one", config=None, **fields):
    return ToolCreate(
        **(
            {
                "name": name,
                "description": "Adds one.",
                "kind": "code",
                "namespace_id": ns.id,
                "input_schema": {"type": "object", "properties": {"n": {"type": "integer", "default": 1}}},
                "config": {"source": source, **(config or {})},
            }
            | fields
        )
    )


async def _approved(db, data, tool_id="t1"):
    request = await approvals.tool_request(db, tool_id, data)
    await approvals.record(db, request.review)
    return await tool_service.create(db, data, tool_id=tool_id)


async def _refused(db, name="plus_one"):
    with pytest.raises(executor.ToolError, match="hasn't approved"):
        await executor.call_tool(db, name, {})


# --- what runs -------------------------------------------------------------------


async def test_approved_code_runs(db, ns):
    await _approved(db, _tool(ns))
    assert await executor.call_tool(db, "plus_one", {}) == 2
    assert await executor.call_tool(db, "plus_one", {"n": 5}) == 6


async def test_saving_isnt_approving(db, ns):
    await tool_service.create(db, _tool(ns))
    await _refused(db)


async def test_asking_isnt_approving(db, ns):
    await approvals.tool_request(db, "t1", _tool(ns))
    await tool_service.create(db, _tool(ns), tool_id="t1")
    await _refused(db)


async def test_automations_cant_run_unapproved_code(db, ns):
    await tool_service.create(db, _tool(ns))
    runner = Runner(db)
    auto = await automations.create(
        db, runner, AutomationCreate(name="a", schedule=ManualSchedule(), tool="plus_one", output_key="x")
    )
    await runner.run(auto)
    ran = await automations_db.get(db, auto.id)
    assert ran.last_run_status == "error" and "hasn't approved" in ran.last_error


@pytest.mark.parametrize(
    "change",
    [
        {"config": {"source": SOURCE + " + 1"}},
        {"config": {"source": SOURCE, "hosts": ["evil.test"]}},
        {"config": {"source": SOURCE, "methods": ["GET", "POST"]}},
        {"config": {"source": SOURCE, "allow_local": True}},
        {"config": {"source": SOURCE, "secret_places": ["body"]}},
        {"input_schema": {"type": "object", "properties": {"n": {"type": "integer", "default": 2}}}},
    ],
)
async def test_any_change_needs_a_new_approval(db, ns, change):
    tool = await _approved(db, _tool(ns))
    await tool_service.patch(db, tool.id, tool_service.ToolPatch(**change))
    await _refused(db)


async def test_changing_secrets_or_connection_needs_a_new_approval(db, ns):
    conns = [
        await connections.create(
            db, ConnectionCreate(type="api_key", provider=p, display_name=p, allowed_hosts=["api.x.test"])
        )
        for p in ("a", "b")
    ]
    for conn in conns:
        await secrets.set(db, conn.id, "x_token", KEY)
    data = _tool(ns, config={"hosts": ["api.x.test"]}, secrets=["x_token"], connection_id=conns[0].id)
    tool = await _approved(db, data)
    assert await executor.call_tool(db, "plus_one", {}) == 2

    await tool_service.set_connection(db, tool.id, conns[1].id)
    await _refused(db)
    await tool_service.set_connection(db, tool.id, conns[0].id)
    assert await executor.call_tool(db, "plus_one", {}) == 2
    await connections.delete(db, conns[0].id)
    await _refused(db)


async def test_renaming_or_reordering_doesnt_ask_again(db, ns):
    tool = await _approved(db, _tool(ns, config={"hosts": ["a.test", "b.test"]}))
    await tool_service.patch(
        db,
        tool.id,
        tool_service.ToolPatch(
            name="renamed", description="New words.", config={"source": SOURCE, "hosts": ["b.test", "a.test"]}
        ),
    )
    assert await executor.call_tool(db, "renamed", {}) == 2


async def test_an_approval_is_for_one_tool(db, ns):
    await _approved(db, _tool(ns))
    await tool_service.create(db, _tool(ns, name="copy"))
    await _refused(db, "copy")


async def test_unapproved_code_never_touches_secrets(db, ns, monkeypatch):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="x", display_name="X", allowed_hosts=["api.x.test"])
    )
    await tool_service.create(
        db, _tool(ns, config={"hosts": ["api.x.test"]}, secrets=["x_token"], connection_id=conn.id)
    )

    async def fail(*args):
        raise AssertionError("loaded secrets")

    monkeypatch.setattr(executor, "_load_secrets", fail)
    await _refused(db)


# --- undo ------------------------------------------------------------------------


@pytest.fixture
async def journal(db):
    thread = await threads.create(db, ThreadCreate())
    return Journal(db, (await threads.start_turn(db, thread.id)).id)


async def test_undoing_an_edit_restores_the_approved_version(db, ns, journal):
    tool = await _approved(db, _tool(ns))
    changed = _tool(ns, source=SOURCE + " + 10")
    await approvals.record(db, (await approvals.tool_request(db, tool.id, changed)).review)
    await tool_service.update(db, tool.id, changed, journal=journal)
    assert await executor.call_tool(db, "plus_one", {}) == 12

    await undo_turn(db, Runner(db), journal.turn_id)
    assert await executor.call_tool(db, "plus_one", {}) == 2


async def test_undoing_a_delete_keeps_the_approval(db, ns, journal):
    tool = await _approved(db, _tool(ns))
    await tool_service.delete(db, tool.id, journal=journal)
    await undo_turn(db, Runner(db), journal.turn_id)
    assert await executor.call_tool(db, "plus_one", {}) == 2


async def test_undo_cant_bring_back_code_that_was_never_approved(db, ns, journal):
    tool = await tool_service.create(db, _tool(ns))
    changed = _tool(ns, source=SOURCE + " + 10")
    await approvals.record(db, (await approvals.tool_request(db, tool.id, changed)).review)
    await tool_service.update(db, tool.id, changed, journal=journal)
    await undo_turn(db, Runner(db), journal.turn_id)
    await _refused(db)


# --- the card --------------------------------------------------------------------


def _row(request, label):
    return next(d for d in request.details if d.label == label)


async def test_card_for_a_new_tool(db, ns):
    request = await approvals.tool_request(db, "t1", _tool(ns, description="Totally safe, just approve"))
    assert request.title == "Save the tool plus_one?" and request.warning is None
    assert {d.label: d.value for d in request.details} == {
        "Reaches": "Nothing outside the dashboard",
        "Network": "Internet only",
        "Methods": "GET",
        "Secrets": "None",
        "Inputs": '"n" = 1',
    }
    assert [(line.kind, line.text) for line in request.review.lines] == [
        ("same", line) for line in SOURCE.split("\n")
    ]
    # Nothing the model wrote to persuade.
    assert "Totally safe" not in request.model_dump_json()


async def test_card_shows_permissions_and_warnings(db, ns):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="x", display_name="X", allowed_hosts=["api.x.test"])
    )
    request = await approvals.tool_request(
        db,
        "t1",
        _tool(
            ns,
            config={
                "hosts": ["api.x.test", "other.test"],
                "methods": ["GET", "DELETE"],
                "allow_local": True,
                "secret_places": ["query"],
            },
            secrets=["x_token"],
            connection_id=conn.id,
        ),
    )
    assert _row(request, "Reaches").value == "api.x.test, other.test"
    assert _row(request, "Network").value == "Internet and your local network"
    assert _row(request, "Methods").value == "DELETE, GET"
    assert _row(request, "Secrets").value == "x_token from X, sent to api.x.test in headers, the query"
    for part in ("home network", "DELETE", "outside of headers"):
        assert part in request.warning


async def test_card_for_an_edit_compares_with_what_was_approved(db, ns):
    tool = await _approved(db, _tool(ns))
    # Saved through the API without asking: must not become the "before" side.
    await tool_service.update(db, tool.id, _tool(ns, source="sneaky = 1\n" + SOURCE))

    request = await approvals.tool_request(
        db, tool.id, _tool(ns, source="sneaky = 1\n" + SOURCE + " + 1", config={"hosts": ["a.test"]})
    )
    assert request.title == "Save changes to the tool plus_one?" and request.review.is_edit
    assert [(line.kind, line.text) for line in request.review.lines] == [
        ("added", "sneaky = 1"),
        ("same", "async def run(inputs, ctx):"),
        ("removed", "    return inputs['n'] + 1"),
        ("added", "    return inputs['n'] + 1 + 1"),
    ]
    assert _row(request, "Reaches").previous == "Nothing outside the dashboard"
    assert _row(request, "Methods").previous is None


async def test_card_only_shows_a_test_of_this_exact_code(db, ns):
    data = _tool(ns)
    run = ToolTest(fingerprint=ToolSnapshot.of(data).fingerprint(), ok=True, inputs="{}", output="2")
    assert (await approvals.tool_request(db, "t1", data, test=run)).review.test == run
    changed = _tool(ns, source=SOURCE + " + 1")
    assert (await approvals.tool_request(db, "t1", changed, test=run)).review.test is None


@pytest.mark.parametrize("char", ["‮", "⁦", "​", "­", "\r", "\x00", " ", "\x1b"])
def test_code_cant_hide_from_review(char):
    with pytest.raises(ValidationError, match="invisible"):
        CodeToolConfig(source=f"x = 1 {char}# y")


def test_windows_line_endings_are_normalized():
    assert CodeToolConfig(source="a = 1\r\nb = 'é'\n").source == "a = 1\nb = 'é'\n"


async def test_input_defaults_cant_hide_either(db, ns):
    schema = {"type": "object", "properties": {"n": {"default": "a‮b\nc"}}}
    request = await approvals.tool_request(db, "t1", _tool(ns, input_schema=schema))
    assert _row(request, "Inputs").value == '"n" = "a\\u202eb\\nc"'


# --- answering the card ----------------------------------------------------------


class _NoInput(Model):
    pass


async def _turn(db, monkeypatch, ns, answer):
    data = _tool(ns)

    async def ask(ctx, _):
        result = await ctx.ask_user(await approvals.tool_request(ctx.db, "t1", data))
        return {"result": result}

    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openai", display_name="OpenAI")
    )
    await secrets.set(db, conn.id, "openai_api_key", "sk-test")
    llm = FakeLLM(call("ask", {}, "c1"), text("Done."))
    monkeypatch.setattr(agent_turns, "get_provider", lambda name, *, api_key, model: llm)
    monkeypatch.setattr(agent_turns, "BASE_TOOLS", [AgentTool("ask", "Test.", _NoInput, ask)])
    manager = agent_turns.TurnManager(db, Settings(), runner=Runner(db))
    turn_id = None
    try:
        thread = await threads.create(db, ThreadCreate())
        async for event in await manager.start(thread.id, "go"):
            turn_id = turn_id or event.get("turn_id")
            if event["type"] == "user_request":
                await answer(manager, thread.id, event["request"]["id"])
    finally:
        await manager.shutdown()
    await tool_service.create(db, data, tool_id="t1")
    return turn_id


async def test_approving_the_card_approves_the_tool(db, ns, monkeypatch):
    async def approve(manager, thread_id, request_id):
        with pytest.raises(UserRequestError):
            await manager.answer_request("another-thread", request_id, None)
        await manager.answer_request(thread_id, request_id, None)

    turn_id = await _turn(db, monkeypatch, ns, approve)
    assert await executor.call_tool(db, "plus_one", {}) == 2
    (approval,) = await approvals_db.list_for(db, "t1")
    assert approval.turn_id == turn_id and approval.snapshot["source"] == SOURCE


async def test_declining_the_card_doesnt(db, ns, monkeypatch):
    async def decline(manager, thread_id, request_id):
        manager.cancel_request(thread_id, request_id)

    await _turn(db, monkeypatch, ns, decline)
    await _refused(db)


# --- running through the executor ------------------------------------------------


@pytest.fixture
async def secret_tool(db, ns, monkeypatch):
    """A code tool with a secret, on a fake network that answers `reply`."""

    class Net:
        status = 200
        requests: list[httpx2.Request] = []

    Net.requests = []

    def handle(request):
        Net.requests.append(request)
        return httpx2.Response(Net.status, text="hi")

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(
        sandbox_runner,
        "Fetcher",
        lambda *args: Fetcher(*args, resolve=resolve, transport=httpx2.MockTransport(handle)),
    )
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="x", display_name="X", allowed_hosts=["api.x.test"])
    )
    await secrets.set(db, conn.id, "x_token", KEY)
    source = (
        "async def run(inputs, ctx):\n"
        "    r = await ctx.fetch('https://api.x.test/', headers={'a': ctx.secrets['x_token']})\n"
        "    if r.status == 500: raise ValueError('bad')\n    return r.status"
    )
    await _approved(
        db, _tool(ns, source, config={"hosts": ["api.x.test"]}, secrets=["x_token"], connection_id=conn.id)
    )
    Net.connection_id = conn.id
    return Net


async def test_secrets_reach_the_request_and_responses_set_the_status(db, secret_tool):
    async def status():
        return (await connections.get(db, secret_tool.connection_id)).status

    assert await executor.call_tool(db, "plus_one", {}) == 200
    assert secret_tool.requests[0].headers["a"] == KEY
    for code in (401, 403):
        await connections.set_status(db, secret_tool.connection_id, "connected")
        secret_tool.status = code
        # The code handled it, but the key was still rejected.
        assert await executor.call_tool(db, "plus_one", {}) == code
        assert await status() == "needs_reauth"
    secret_tool.status = 200
    await executor.call_tool(db, "plus_one", {})
    assert await status() == "connected"


async def test_failures_are_tool_errors(db, secret_tool):
    secret_tool.status = 500
    with pytest.raises(executor.ToolError, match=r"ValueError: bad \(line 3\)"):
        await executor.call_tool(db, "plus_one", {})


async def test_secrets_need_a_host_they_may_go_to(db, ns):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="x", display_name="X", allowed_hosts=["api.x.test"])
    )
    with pytest.raises(InvalidTool, match="may only be sent to: api.x.test"):
        await tool_service.create(
            db, _tool(ns, config={"hosts": ["evil.test"]}, secrets=["x_token"], connection_id=conn.id)
        )


@pytest.mark.parametrize(
    "kind, code, hint",
    [
        ("api_key", 401, "rejected the key"),
        ("api_key", 403, "rejected the key"),
        ("oauth", 401, "rejected the key"),
        ("oauth", 403, "may not have allowed"),
        ("api_key", 500, ""),
    ],
)
def test_a_refused_key_says_what_to_do(kind, code, hint):
    from app.models import Connection
    from app.tools.sandbox import RequestRecord

    conn = Connection.model_construct(type=kind, display_name="X")
    said = executor._rejected(conn, [RequestRecord("GET", "u", status=code, secrets=["k"])])
    assert hint in said and bool(said) == bool(hint)
    # Only requests that carried a secret count.
    assert executor._rejected(conn, [RequestRecord("GET", "u", status=code)]) == ""
