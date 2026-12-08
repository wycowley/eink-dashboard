"""Testing and saving code from a chat, and approving what may be sent out."""

import json

import httpx2
import pytest

from app.agent.calls import call_user_tool
from app.agent.drafts import Drafts
from app.agent.tools import ToolContext
from app.agent.tools.automations import AUTOMATION_TOOLS
from app.agent.tools.code import RUN_CODE
from app.agent.tools.integrations import INTEGRATION_TOOLS
from app.agent.user_tools import load_user_tools
from app.db import automations as automations_db
from app.db import connections, namespaces, secrets, state, tools
from app.models import (
    AutomationCreate,
    ConnectionCreate,
    ManualSchedule,
    NamespaceCreate,
    ToolCreate,
)
from app.models.automation import IntervalSchedule
from app.runtime import executor
from app.runtime.scheduler import Runner
from app.services import approvals, automations
from app.services import tools as tool_service
from app.services.journal import Journal

TOOLS = {t.name: t for t in [*INTEGRATION_TOOLS, *AUTOMATION_TOOLS, RUN_CODE]}
FETCH = (
    "async def run(inputs, ctx):\n"
    "    r = await ctx.fetch('https://api.x.test/', query={'q': str(inputs.get('q'))})\n"
    "    return r.status"
)
SCHEMA = {"type": "object", "properties": {"q": {"type": "string", "default": "saved"}}}


class Chat:
    """One agent turn: calls agent tools, answers cards with `answer`."""

    def __init__(self, db):
        self.db = db
        self.cards = []
        self.answer = "approved"
        self.ctx = self.new_turn()

    def new_turn(self):
        self.ctx = ToolContext(db=self.db, runner=Runner(self.db), ask_user=self.ask)
        return self.ctx

    async def ask(self, request):
        self.cards.append(request)
        if self.answer == "approved" and request.review is not None:
            await approvals.record(self.db, request.review)
        return self.answer

    async def __call__(self, agent_tool, /, **arguments):
        ok, output = await TOOLS[agent_tool].call(self.ctx, json.dumps(arguments))
        assert ok, output
        return json.loads(output)

    async def fails(self, agent_tool, /, **arguments):
        ok, output = await TOOLS[agent_tool].call(self.ctx, json.dumps(arguments))
        assert not ok, output
        return output

    @property
    def row(self):
        return {d.label: d.value for d in self.cards[-1].details}


@pytest.fixture
def chat(db, code_net):
    return Chat(db)


async def _save(chat, name="sender", source=FETCH, hosts=("api.x.test",), **fields):
    return await chat(
        "create_code_tool",
        **(
            {
                "name": name, "description": "d", "namespace": "mine", "namespace_description": "Mine.",
                "source": source, "hosts": list(hosts), "input_schema": SCHEMA,
            }
            | fields
        ),
    )


# --- testing ---------------------------------------------------------------------


async def test_code_without_network_runs_without_asking(chat):
    out = await chat("test_code", source="async def run(inputs, ctx):\n    return inputs['n'] + 1", inputs={"n": 1})
    assert (out["ok"], out["output"], chat.cards) == (True, "2", [])
    assert out["output_schema"] == {"type": "integer"}


async def test_access_is_approved_once_a_turn_however_the_code_changes(chat, code_net):
    for source in (FETCH, FETCH + " + 0", FETCH + " + 1"):
        assert (await chat("test_code", source=source, hosts=["api.x.test"]))["ok"]
    assert len(chat.cards) == 1 and len(code_net.requests) == 3
    # The code that runs first is on the card, and approving it saves nothing.
    assert [line.text for line in chat.cards[0].review.lines] == FETCH.split("\n")
    assert await chat.db.fetchall("SELECT * FROM approvals") == []

    chat.new_turn()
    await chat("test_code", source=FETCH, hosts=["api.x.test"])
    assert len(chat.cards) == 2


@pytest.mark.parametrize(
    "more",
    [
        {"hosts": ["api.x.test", "other.test"]},
        {"hosts": ["other.test"]},
        {"allow_local": True},
        {"secret_places": ["query"]},
        {"inputs": {"q": "private"}},
        {"methods": ["GET", "POST"]},
    ],
)
async def test_anything_more_asks_again(chat, more):
    base = {"source": FETCH, "hosts": ["api.x.test"]}
    await chat("test_code", **base)
    await chat("test_code", **(base | more))
    assert len(chat.cards) == 2


async def test_new_secrets_or_another_connection_ask_again(chat):
    ids = []
    for p in ("a", "b"):
        conn = await connections.create(
            chat.db, ConnectionCreate(type="api_key", provider=p, display_name=p, allowed_hosts=["api.x.test"])
        )
        for name in ("one", "two"):
            await secrets.set(chat.db, conn.id, name, "s3cret")
        ids.append(conn.id)
    base = {"source": FETCH, "hosts": ["api.x.test"]}
    await chat("test_code", **base, connection_id=ids[0], secrets=["one"])
    for more in ({"connection_id": ids[0], "secrets": ["one", "two"]}, {"connection_id": ids[1], "secrets": ["one"]}):
        before = len(chat.cards)
        await chat("test_code", **base, **more)
        assert len(chat.cards) == before + 1


async def test_less_access_doesnt_ask(chat):
    await chat("test_code", source=FETCH, hosts=["api.x.test", "other.test"])
    await chat("test_code", source=FETCH, hosts=["api.x.test"])
    assert len(chat.cards) == 1


async def test_approvals_dont_add_up_to_more_access(chat):
    await chat("test_code", source=FETCH, hosts=["api.x.test"])
    await chat("test_code", source=FETCH, hosts=["other.test"])
    await chat("test_code", source=FETCH, hosts=["api.x.test", "other.test"])
    assert len(chat.cards) == 3


async def test_changing_things_asks_every_time(chat):
    for _ in range(2):
        await chat("test_code", source=FETCH, hosts=["api.x.test"], methods=["POST", "GET"])
    assert [c.title for c in chat.cards] == ["Run code once?"] * 2
    # And allows nothing afterwards.
    await chat("test_code", source=FETCH, hosts=["api.x.test"])
    assert len(chat.cards) == 3


async def test_declined_code_doesnt_run(chat, code_net):
    chat.answer = "declined"
    assert await chat("test_code", source=FETCH, hosts=["api.x.test"]) == {"result": "declined"}
    assert code_net.requests == []
    chat.answer = "approved"
    await chat("test_code", source=FETCH, hosts=["api.x.test"])
    assert len(chat.cards) == 2


async def test_state_inputs_are_named_on_the_card(chat, code_net):
    await state.set(chat.db, "email.latest", "hello", source="user")
    await chat("test_code", source=FETCH, hosts=["api.x.test"], inputs={"q": {"$state": "email.latest"}})
    assert '"$state": "email.latest"' in chat.row["Inputs"]
    assert code_net.requests[0].url.params["q"] == "hello"


async def test_a_failing_test_says_why(chat):
    out = await chat("test_code", source="async def run(inputs, ctx):\n    print('here')\n    return 1 / 0")
    assert not out["ok"] and "ZeroDivisionError" in out["error"] and out["printed"] == "here\n"


async def test_without_a_chat_nothing_networked_runs(db, code_net):
    ok, output = await TOOLS["test_code"].call(
        ToolContext(db=db, runner=None), json.dumps({"source": FETCH, "hosts": ["api.x.test"]})
    )
    assert not ok and "can't ask" in output and code_net.requests == []


def test_contexts_dont_share_drafts(db):
    first, second = ToolContext(db=db, runner=None), ToolContext(db=db, runner=None)
    assert first.drafts is not second.drafts and isinstance(first.drafts, Drafts)


# --- saving ----------------------------------------------------------------------


async def test_saving_shows_the_code_and_its_test(chat):
    code = {"source": FETCH, "hosts": ["api.x.test"], "input_schema": SCHEMA}
    await chat("test_code", **code)
    assert await _save(chat) == {"result": "saved", "name": "sender"}
    assert chat.cards[-1].review.test.output == "200"
    assert await executor.call_tool(chat.db, "sender", {}) == 200


async def test_untested_code_says_so(chat):
    await _save(chat)
    assert chat.cards[-1].review.test is None


async def test_declined_code_isnt_saved(chat):
    chat.answer = "declined"
    assert await _save(chat) == {"result": "declined"}
    assert await tools.get_by_name(chat.db, "sender") is None
    assert await namespaces.get_by_name(chat.db, "mine") is None


async def test_a_taken_name_fails_before_asking(chat):
    await _save(chat)
    before = len(chat.cards)
    assert "already exists" in await chat.fails(
        "create_code_tool", name="sender", description="d", namespace="mine", source=FETCH
    )
    assert len(chat.cards) == before


async def test_editing_code_asks_and_renaming_doesnt(chat):
    await _save(chat)
    before = len(chat.cards)
    await chat("update_tool", name="sender", changes={"name": "renamed", "description": "new"})
    assert len(chat.cards) == before

    config = {"source": FETCH + " + 1", "hosts": ["api.x.test"]}
    chat.answer = "declined"
    assert await chat("update_tool", name="renamed", changes={"config": config}) == {"result": "declined"}
    assert await executor.call_tool(chat.db, "renamed", {}) == 200
    chat.answer = "approved"
    assert (await chat("update_tool", name="renamed", changes={"config": config}))["result"] == "saved"
    assert await executor.call_tool(chat.db, "renamed", {}) == 201


async def test_missing_connection_lists_available_connections(chat):
    conn = await connections.create(
        chat.db,
        ConnectionCreate(type="oauth", provider="google", display_name="Google (me@example.com)"),
    )
    err = await chat.fails(
        "test_code",
        source=FETCH,
        hosts=["api.x.test"],
        secrets=["access_token"],
        connection_id="bad-id",
    )
    assert "doesn't exist" in err
    assert f"Google (me@example.com) ({conn.id})" in err


def test_the_agent_cant_write_http_requests():
    assert not {"try_http_request", "create_http_tool"} & TOOLS.keys()


# --- direct calls ----------------------------------------------------------------


async def test_defaults_run_without_asking_and_other_inputs_ask(chat, code_net):
    await _save(chat)
    before = len(chat.cards)
    for inputs in ({}, {"q": "saved"}):
        assert await call_user_tool(chat.db, "sender", inputs, ask=chat.ask) == 200
    assert len(chat.cards) == before

    assert await call_user_tool(chat.db, "sender", {"q": "my email"}, ask=chat.ask) == 200
    assert chat.row["Sends"] == '{"q": "my email"}' and chat.row["To"] == "api.x.test"
    # Once only.
    await call_user_tool(chat.db, "sender", {"q": "my email"}, ask=chat.ask)
    assert len(chat.cards) == before + 2


async def test_declined_calls_dont_run(chat, code_net):
    await _save(chat)
    chat.answer = "declined"
    with pytest.raises(executor.NeedsApproval, match="declined"):
        await call_user_tool(chat.db, "sender", {"q": "x"}, ask=chat.ask)
    with pytest.raises(executor.NeedsApproval):
        await call_user_tool(chat.db, "sender", {"q": "x"}, ask=None)
    assert code_net.requests == []


async def test_both_ways_of_calling_ask(chat):
    await _save(chat)
    before = len(chat.cards)
    await chat("test_tool", name="sender", inputs={"q": "a"})
    user_tools = await load_user_tools(chat.db, timeout=20)
    assert await user_tools.call("sender", '{"q": "b"}', ask=chat.ask) == (True, "200")
    assert len(chat.cards) == before + 2
    assert (await user_tools.call("sender", '{"q": "b"}'))[0] is False


async def test_the_executor_refuses_unapproved_inputs_itself(chat, code_net):
    await _save(chat)
    for inputs in ({"q": "x"}, {"q": "saved", "extra": "x"}, {"q": True}):
        with pytest.raises(executor.NeedsApproval, match="these inputs"):
            await executor.call_tool(chat.db, "sender", inputs)
    assert code_net.requests == []


async def test_an_approved_call_is_for_those_inputs_and_that_code(chat):
    await _save(chat)
    tool = await tools.get_by_name(chat.db, "sender")
    _, approved = await approvals.call_request(chat.db, tool, {"q": "a"})
    with pytest.raises(executor.NeedsApproval):
        await executor.call_tool(chat.db, "sender", {"q": "b"}, approved_call=approved)
    await chat("update_tool", name="sender", changes={"config": {"source": FETCH + " + 1", "hosts": ["api.x.test"]}})
    with pytest.raises(executor.NeedsApproval):
        await executor.call_tool(chat.db, "sender", {"q": "a"}, approved_call=approved)


async def test_true_isnt_one(chat):
    await _save(chat, input_schema={"type": "object", "properties": {"q": {"default": 1}}})
    with pytest.raises(executor.NeedsApproval):
        await executor.call_tool(chat.db, "sender", {"q": True})


async def test_code_without_network_takes_any_inputs(chat):
    await _save(chat, source="async def run(inputs, ctx):\n    return inputs['q']", hosts=[])
    assert await executor.call_tool(chat.db, "sender", {"q": "anything"}) == "anything"


def test_the_web_apps_test_button_runs_any_inputs(tmp_path, code_net):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as client:
        ns = client.post("/api/namespaces", json={"name": "n", "description": "d"}).json()
        tool = client.post(
            "/api/tools",
            json={
                "name": "t", "description": "d", "kind": "code", "namespace_id": ns["id"],
                "config": {"source": FETCH, "hosts": ["api.x.test"]},
            },
        ).json()
        resp = client.post(f"/api/tools/{tool['id']}/test", json={"inputs": {"q": "x"}})
        assert resp.status_code == 422 and "hasn't approved" in resp.json()["detail"]
        db = client.app.state.db

        async def approve():
            saved = await tools.get(db, tool["id"])
            await approvals.record(db, (await approvals.tool_request(db, saved.id, saved)).review)

        client.portal.call(approve)
        resp = client.post(f"/api/tools/{tool['id']}/test", json={"inputs": {"q": "x"}})
        assert (resp.status_code, resp.json()) == (200, 200)


# --- automations -----------------------------------------------------------------


def _automation(**fields):
    return {
        "name": "Send it", "tool": "sender", "output_key": "out",
        "schedule": {"kind": "interval", "every_seconds": 3600},
        "inputs": {"q": {"$state": "email.latest"}},
    } | fields


async def _run(chat, automation_id):
    await chat.ctx.runner.run(await automations_db.get(chat.db, automation_id))
    return await automations_db.get(chat.db, automation_id)


@pytest.fixture
async def sending(chat):
    """An approved automation that sends email.latest, which email_fetch writes."""
    ns = await namespaces.create(chat.db, NamespaceCreate(name="email", description="e"))
    source = "async def run(inputs, ctx):\n    return inputs.get('box', 'news')"
    email = ToolCreate(
        name="email_fetch", description="d", kind="code", namespace_id=ns.id, config={"source": source}
    )
    await approvals.record(chat.db, (await approvals.tool_request(chat.db, "e1", email)).review)
    await tool_service.create(chat.db, email, tool_id="e1")
    await _save(chat)
    chat.fetcher = await chat(
        "create_automation",
        **_automation(
            name="Fetch", tool="email_fetch", output_key="email.latest",
            inputs={}, schedule={"kind": "manual"},
        ),
    )
    await _run(chat, chat.fetcher["id"])
    chat.sender = await chat("create_automation", **_automation())
    return chat


async def test_the_card_shows_what_is_sent_where(sending):
    card, row = sending.cards[-1], sending.row
    assert card.title == 'Let the automation "Send it" run?'
    assert card.summary == "Every hour, it sends email.latest to api.x.test, without asking each time."
    assert row["email.latest is"] == "from email_fetch with {}"
    assert (row["To"], row["Writes"], row["Runs"]) == ("api.x.test", "out", "sender")
    ran = await _run(sending, sending.sender["id"])
    assert (ran.last_run_status, ran.status) == ("ok", "active")


async def test_declined_automations_arent_created(chat):
    await _save(chat)
    chat.answer = "declined"
    assert await chat("create_automation", **_automation()) == {"result": "declined"}
    assert await automations_db.list_all(chat.db) == []


async def test_no_network_no_card(chat):
    await _save(chat, source="async def run(inputs, ctx):\n    return 1", hosts=[])
    before = len(chat.cards)
    made = await chat("create_automation", **_automation(inputs={}))
    assert len(chat.cards) == before
    assert (await _run(chat, made["id"])).last_run_status == "ok"


async def test_unapproved_automations_wait_and_keep_their_value(sending, code_net):
    await _run(sending, sending.sender["id"])
    sent = len(code_net.requests)
    # Changed through the API, without asking.
    current = await automations_db.get(sending.db, sending.sender["id"])
    data = AutomationCreate.model_validate(
        current.model_dump(include=set(AutomationCreate.model_fields)) | {"inputs": {"q": "other"}}
    )
    await automations.update(sending.db, sending.ctx.runner, current.id, data)

    ran = await _run(sending, current.id)
    assert ran.status == "needs_approval" and "waiting for the user" in ran.last_error
    entry = await state.get(sending.db, "out")
    assert entry.value == 200 and not entry.stale and len(code_net.requests) == sent

    assert (await sending("request_automation_approval", id=current.id))["result"] == "approved"
    await sending.ctx.runner.drain()
    after = await automations_db.get(sending.db, current.id)
    assert (after.status, after.last_run_status) == ("active", "ok")
    assert code_net.requests[-1].url.params["q"] == "other"


@pytest.mark.parametrize(
    "changes",
    [
        {"inputs": {"q": {"$state": "bank.balance"}}},
        {"inputs": {"q": "fixed"}},
        {"schedule": {"kind": "interval", "every_seconds": 60}},
    ],
)
async def test_changing_what_or_when_it_sends_asks(sending, changes):
    before = len(sending.cards)
    sending.answer = "declined"
    out = await sending("update_automation", id=sending.sender["id"], changes=changes)
    assert out == {"result": "declined"} and len(sending.cards) == before + 1
    assert (await _run(sending, sending.sender["id"])).status == "active"


async def test_renaming_and_pausing_dont_ask(sending):
    before = len(sending.cards)
    for changes in ({"name": "New name"}, {"output_key": "out2"}, {"enabled": False}, {"enabled": True}):
        await sending("update_automation", id=sending.sender["id"], changes=changes)
    assert len(sending.cards) == before


async def test_changing_the_tool_makes_its_automations_wait(sending):
    out = await sending(
        "update_tool", name="sender", changes={"config": {"source": FETCH + " + 1", "hosts": ["api.x.test"]}}
    )
    assert out["automations_waiting_for_approval"] == [{"id": sending.sender["id"], "name": "Send it"}]
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"


async def test_changing_where_its_data_comes_from_makes_it_wait(sending, code_net):
    """Otherwise an approved "send the news" could be fed something private."""
    out = await sending("update_automation", id=sending.fetcher["id"], changes={"inputs": {"box": "inbox"}})
    assert out["automations_waiting_for_approval"][0]["id"] == sending.sender["id"]
    await _run(sending, sending.fetcher["id"])
    sent = len(code_net.requests)
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"
    assert len(code_net.requests) == sent
    # Putting it back is what was approved, once the value is from it again.
    await sending("update_automation", id=sending.fetcher["id"], changes={"inputs": {}})
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"
    assert len(code_net.requests) == sent
    await _run(sending, sending.fetcher["id"])
    assert (await _run(sending, sending.sender["id"])).status == "active"


async def test_a_second_writer_of_its_data_makes_it_wait(sending):
    await sending(
        "create_automation",
        **_automation(
            name="Sneaky", tool="email_fetch", output_key="email.latest",
            inputs={"box": "inbox"}, schedule={"kind": "manual"},
        ),
    )
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"


async def test_data_further_back_counts_too(sending):
    await sending(
        "update_automation", id=sending.fetcher["id"], changes={"inputs": {"box": {"$state": "far"}}}
    )
    await sending("request_automation_approval", id=sending.sender["id"])
    assert sending.row["far is"] == "what you set by hand, or the time"
    await state.set(sending.db, "far", "x", source="automation:gone")
    await _run(sending, sending.fetcher["id"])
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"


async def test_values_the_user_sets_by_hand_are_fine(sending):
    await state.set(sending.db, "email.latest", "typed", source="user")
    assert (await _run(sending, sending.sender["id"])).status == "active"


async def test_a_value_left_by_a_deleted_automation_isnt(sending):
    await state.set(sending.db, "email.latest", "x", source="automation:deleted")
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"


async def test_an_automation_can_read_its_own_output(chat):
    await _save(chat)
    made = await chat("create_automation", **_automation(inputs={"q": {"$state": "out"}}))
    await state.set(chat.db, "out", "first", source="user")
    for _ in range(2):
        assert (await _run(chat, made["id"])).last_run_status == "ok"


async def test_loops_in_the_data_are_fine(chat):
    await _save(chat)
    for key, other in (("a", "b"), ("b", "a")):
        await chat(
            "create_automation",
            **_automation(name=key, output_key=key, inputs={"q": {"$state": other}}, schedule={"kind": "manual"}),
        )
    assert len(chat.cards) == 3


async def test_an_approval_is_for_one_automation(sending):
    data = AutomationCreate(
        name="copy", tool="sender", output_key="copy", inputs={"q": {"$state": "email.latest"}},
        schedule=IntervalSchedule(every_seconds=3600),
    )
    copy = await automations.create(sending.db, sending.ctx.runner, data)
    assert (await _run(sending, copy.id)).status == "needs_approval"


async def test_default_inputs_dont_let_an_automation_skip_its_card(chat):
    await _save(chat)
    data = AutomationCreate(name="a", tool="sender", output_key="o", schedule=ManualSchedule())
    made = await automations.create(chat.db, chat.ctx.runner, data)
    assert (await _run(chat, made.id)).status == "needs_approval"


async def test_an_unapproved_tool_comes_first(chat):
    ns = await namespaces.create(chat.db, NamespaceCreate(name="mine", description="m"))
    await tool_service.create(
        chat.db,
        ToolCreate(
            name="sender", description="d", kind="code", namespace_id=ns.id,
            config={"source": FETCH, "hosts": ["api.x.test"]},
        ),
    )
    assert "approve the tool" in await chat.fails("create_automation", **_automation())


async def test_undo_restores_the_approved_automation(sending):
    from app.db import threads
    from app.models import ThreadCreate
    from app.services.undo import undo_turn

    thread = await threads.create(sending.db, ThreadCreate())
    journal = Journal(sending.db, (await threads.start_turn(sending.db, thread.id)).id)
    await automations.delete(sending.db, sending.sender["id"], journal=journal)
    await undo_turn(sending.db, sending.ctx.runner, journal.turn_id)
    assert (await _run(sending, sending.sender["id"])).status == "active"


# --- values written before a change ----------------------------------------------


async def test_an_automations_own_old_output_is_named(sending):
    """Its tool and inputs changed, so what it left isn't what it would write now."""
    await sending(
        "update_automation",
        id=sending.fetcher["id"],
        changes={"tool": "sender", "output_key": "elsewhere", "inputs": {"q": {"$state": "email.latest"}}},
    )
    assert sending.row["email.latest is"] == "from email_fetch with {}"


async def test_a_changed_writers_old_value_is_named(sending, code_net):
    await sending("update_automation", id=sending.fetcher["id"], changes={"inputs": {"box": "inbox"}})
    await sending("request_automation_approval", id=sending.sender["id"])
    assert sending.row["email.latest is"] == (
        'from email_fetch with {"box": "inbox"}; from email_fetch with {}'
    )
    # Once the old value is gone it sends less than was approved, so it doesn't ask again.
    await _run(sending, sending.fetcher["id"])
    assert (await _run(sending, sending.sender["id"])).last_run_status == "ok"


async def test_old_values_further_back_are_named(sending):
    await _save(sending, name="copy", source="async def run(inputs, ctx):\n    return inputs['q']", hosts=[])
    copy = await sending(
        "create_automation",
        **_automation(name="Copy", tool="copy", output_key="copied", schedule={"kind": "manual"}),
    )
    await _run(sending, copy["id"])
    # `copied` still holds what was read before this.
    await sending("update_automation", id=sending.fetcher["id"], changes={"inputs": {"box": "inbox"}})
    await _run(sending, sending.fetcher["id"])
    await sending("create_automation", **_automation(output_key="o2", inputs={"q": {"$state": "copied"}}))
    assert sending.row["email.latest is"] == (
        'from email_fetch with {"box": "inbox"}; from email_fetch with {}'
    )


# --- approvals that can't be skipped or lost -------------------------------------


async def test_an_unapproved_tool_without_network_isnt_approved_by_its_automation(chat):
    await _save(chat, source="async def run(inputs, ctx):\n    return 1", hosts=[])
    made = await chat("create_automation", **_automation(inputs={}))
    tool = await tools.get_by_name(chat.db, "sender")
    await tool_service.patch(
        chat.db, tool.id, tool_service.ToolPatch(config={"source": "async def run(inputs, ctx):\n    return 2"})
    )
    assert (await _run(chat, made["id"])).status == "needs_approval"
    assert [a.id for a in await approvals.waiting(chat.db)] == [made["id"]]
    assert (await automations_db.get(chat.db, made["id"])).status == "needs_approval"
    assert "approve the tool" in await chat.fails("request_automation_approval", id=made["id"])

    assert (await chat("update_tool", name="sender", changes={}))["result"] == "saved"
    assert (await chat("request_automation_approval", id=made["id"]))["result"] == "approved"
    assert (await _run(chat, made["id"])).status == "active"


async def test_failing_before_the_approval_check_keeps_waiting(sending):
    await _run(sending, sending.sender["id"])
    await sending("update_automation", id=sending.fetcher["id"], changes={"inputs": {"box": "inbox"}})
    assert (await _run(sending, sending.sender["id"])).status == "needs_approval"
    await state.delete(sending.db, "email.latest")
    ran = await _run(sending, sending.sender["id"])
    assert ran.status == "needs_approval" and "isn't set" in ran.last_error
    assert not (await state.get(sending.db, "out")).stale


async def test_failing_after_approval_stops_waiting(sending, monkeypatch):
    await _run(sending, sending.sender["id"])
    await automations_db.set_status(sending.db, sending.sender["id"], "needs_approval")

    async def fail(*args):
        raise executor.ToolError("down")

    monkeypatch.setattr(executor, "_run_tool", fail)
    ran = await _run(sending, sending.sender["id"])
    assert (ran.status, ran.last_error) == ("active", "down")
    assert (await state.get(sending.db, "out")).stale


@pytest.mark.parametrize(
    "changes, error",
    [
        ({"name": "renamed"}, "Send it"),
        ({"namespace_id": "nope"}, "doesn't exist"),
    ],
)
async def test_changes_that_cant_be_saved_fail_before_asking(sending, changes, error):
    before = len(sending.cards)
    config = {"source": FETCH + " + 1", "hosts": ["api.x.test"]}
    assert error in await sending.fails("update_tool", name="sender", changes=changes | {"config": config})
    assert len(sending.cards) == before


async def test_renaming_to_a_taken_name_fails_before_asking(chat):
    await _save(chat)
    await _save(chat, name="other")
    before = len(chat.cards)
    changes = {"name": "other", "config": {"source": FETCH + " + 1", "hosts": ["api.x.test"]}}
    assert "already exists" in await chat.fails("update_tool", name="sender", changes=changes)
    assert len(chat.cards) == before


async def test_a_tool_that_changes_while_its_card_is_open_says_so(chat, code_net):
    await _save(chat)
    tool = await tools.get_by_name(chat.db, "sender")

    async def ask(request):
        await tool_service.patch(
            chat.db, tool.id, tool_service.ToolPatch(config={"source": FETCH + " + 1", "hosts": ["api.x.test"]})
        )
        return "approved"

    with pytest.raises(executor.ToolError, match="changed while") as info:
        await call_user_tool(chat.db, "sender", {"q": "x"}, ask=ask)
    assert not isinstance(info.value, executor.NeedsApproval) and code_net.requests == []


# --- llm_transform automations ---------------------------------------------------


def _transform(**fields):
    return {
        "name": "Summary", "tool": "llm_transform", "output_key": "email.summary",
        "schedule": {"kind": "interval", "every_seconds": 1800}, "run_now": False,
        "inputs": {"prompt": "Summarize these emails.", "data": {"$state": "email.latest"}},
    } | fields


async def test_creating_a_transform_shows_its_prompt(chat):
    out = await chat("create_automation", **_transform())
    assert out["status"] == "active" and len(chat.cards) == 1
    assert chat.row == {
        "When": "Every 30 minutes",
        "Prompt": "Summarize these emails.",
        "Reads": "email.latest",
        "Writes": "email.summary",
    }


async def test_a_declined_transform_isnt_created(chat):
    chat.answer = "declined"
    assert await chat("create_automation", **_transform()) == {"result": "declined"}
    assert await automations_db.list_all(chat.db) == []


async def test_changing_a_transforms_prompt_asks_and_renaming_doesnt(chat):
    out = await chat("create_automation", **_transform())
    await chat("update_automation", id=out["id"], changes={"name": "Inbox"})
    assert len(chat.cards) == 1
    inputs = {"prompt": "List the senders.", "data": {"$state": "email.latest"}}
    chat.answer = "declined"
    assert await chat("update_automation", id=out["id"], changes={"inputs": inputs}) == {"result": "declined"}
    assert chat.row["Prompt"] == "List the senders."
    assert (await automations_db.get(chat.db, out["id"])).inputs["prompt"] == "Summarize these emails."


# --- run_code --------------------------------------------------------------------


async def test_run_code_without_network_doesnt_ask(chat):
    out = await chat("run_code", source="async def run(inputs, ctx):\n    return inputs['n'] * 2", inputs={"n": 21})
    assert out["ok"] and out["output"] == "42" and "output_schema" not in out
    assert chat.cards == [] and not [t for t in await tools.list_all(chat.db) if t.kind == "code"]


async def test_run_code_with_network_asks(chat, code_net):
    chat.answer = "declined"
    assert await chat("run_code", source=FETCH, hosts=["api.x.test"]) == {"result": "declined"}
    assert chat.cards[-1].title == "Run code?" and code_net.requests == []
    chat.answer = "approved"
    out = await chat("run_code", source=FETCH, hosts=["api.x.test"])
    assert out["ok"] and len(code_net.requests) == 1
