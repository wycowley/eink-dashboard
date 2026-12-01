import json

import pytest

from app.agent import turns as agent_turns
from app.agent.tools import AgentTool, ToolContext
from app.config import Settings
from app.db import connections, secrets, threads
from app.models import ApprovalDetail, ApprovalRequest, ConnectionCreate, ThreadCreate, ThreadDetail
from app.models.common import Model
from app.runtime.scheduler import Runner
from app.services.errors import UserRequestError

from .test_agent import FakeLLM, call, text


class _NoInput(Model):
    pass


async def _ask_approval(ctx: ToolContext, _: _NoInput) -> dict[str, str]:
    result = await ctx.ask_user(
        ApprovalRequest(
            id="r1",
            title="Connect Notion?",
            summary="The dashboard will sign in to Notion.",
            details=[ApprovalDetail(label="Server", value="mcp.notion.com")],
        )
    )
    return {"result": result}


ASK = AgentTool("ask_approval", "Test tool.", _NoInput, _ask_approval)


async def _turn(db, monkeypatch, answer):
    """One turn that asks for approval; `answer(manager, thread_id, request)` responds."""
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openai", display_name="OpenAI")
    )
    await secrets.set(db, conn.id, "openai_api_key", "sk-test")
    llm = FakeLLM(call("ask_approval", {}, "c1"), text("Done."))
    monkeypatch.setattr(agent_turns, "get_provider", lambda name, *, api_key, model: llm)
    monkeypatch.setattr(agent_turns, "BASE_TOOLS", [ASK])
    manager = agent_turns.TurnManager(db, Settings(), runner=Runner(db))
    try:
        thread = await threads.create(db, ThreadCreate())
        events = []
        async for event in await manager.start(thread.id, "connect notion"):
            events.append(event)
            if event["type"] == "user_request":
                pending = manager.pending_request(thread.id)
                assert isinstance(pending, ApprovalRequest) and pending.id == "r1"
                await answer(manager, thread.id, event["request"])
        assert manager.pending_request(thread.id) is None
        (result,) = [e for e in events if e["type"] == "tool_result"]
        closed = [e["result"] for e in events if e["type"] == "user_request_closed"]
        return json.loads(result["output"])["result"], closed
    finally:
        await manager.shutdown()


async def test_approved(db, monkeypatch):
    async def approve(manager, thread_id, request):
        assert request["kind"] == "approval"
        assert request["details"] == [{"label": "Server", "value": "mcp.notion.com", "previous": None}]
        with pytest.raises(UserRequestError):
            await manager.answer_request(thread_id, request["id"], "a value")
        await manager.answer_request(thread_id, request["id"], None)

    assert await _turn(db, monkeypatch, approve) == ("approved", ["approved"])


async def test_declined(db, monkeypatch):
    async def decline(manager, thread_id, request):
        manager.cancel_request(thread_id, request["id"])
        with pytest.raises(UserRequestError):
            manager.cancel_request(thread_id, request["id"])

    assert await _turn(db, monkeypatch, decline) == ("declined", ["declined"])


async def test_timed_out(db, monkeypatch):
    async def ignore(manager, thread_id, request):
        pass

    original = agent_turns.TurnManager.__init__

    def short(self, db, settings, runner):
        original(self, db, Settings(user_request_timeout_seconds=0.01), runner)

    monkeypatch.setattr(agent_turns.TurnManager, "__init__", short)
    assert await _turn(db, monkeypatch, ignore) == ("timed_out", ["timed_out"])


def test_thread_detail_carries_the_card_kind():
    detail = ThreadDetail.model_validate(
        {
            "id": "t", "title": "", "created_at": "2026-11-19T00:00:00Z",
            "updated_at": "2026-11-19T00:00:00Z", "turns": [], "items": [], "usage": {},
            "context_tokens": 0, "suggest_new_thread": False, "context_nudge_tokens": 100,
            "pending_request": {"kind": "approval", "id": "r", "title": "T", "summary": "S"},
        }
    )
    assert isinstance(detail.pending_request, ApprovalRequest)
    assert detail.model_dump(mode="json")["pending_request"]["approve_label"] == "Approve"
