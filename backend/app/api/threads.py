"""Agent threads. A turn's reply streams back as server-sent events."""

import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.agent.turns import LLMNotConfigured, TurnInProgress
from app.db import agent_changes, llm_calls, threads
from app.models import (
    Change,
    RequestAnswer,
    Thread,
    ThreadCreate,
    ThreadDetail,
    Turn,
    TurnCreate,
    UndoResult,
)
from app.services.undo import undo_turn

from .deps import DB, AppSettings, AutomationRunner, Turns
from .errors import found, not_found

router = APIRouter(prefix="/threads", tags=["threads"])


@router.get("")
async def list_threads(
    db: DB,
    days: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Thread]:
    """Most recently active first. With `days`, only threads with a message that were
    active in that many days."""
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat() if days else None
    return await threads.list_all(db, since=since, limit=limit, offset=offset)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_thread(db: DB, data: ThreadCreate) -> Thread:
    return await threads.create(db, data)


@router.get("/{thread_id}")
async def get_thread(
    db: DB, settings: AppSettings, manager: Turns, thread_id: str
) -> ThreadDetail:
    thread = found(await threads.get(db, thread_id), "thread", thread_id)
    turn_usage = await llm_calls.turn_totals(db, thread_id)
    changes = await agent_changes.live_counts(db, thread_id)
    turns = [
        t.model_copy(
            update={"changes": changes.get(t.id, 0)}
            | ({"usage": turn_usage[t.id]} if t.id in turn_usage else {})
        )
        for t in await threads.list_turns(db, thread_id)
    ]
    context_tokens = await llm_calls.context_tokens(db, thread_id)
    return ThreadDetail(
        **thread.model_dump(),
        turns=turns,
        items=await threads.list_items(db, thread_id),
        usage=await llm_calls.thread_totals(db, thread_id),
        context_tokens=context_tokens,
        suggest_new_thread=context_tokens >= settings.agent_context_nudge_tokens,
        context_nudge_tokens=settings.agent_context_nudge_tokens,
        pending_request=manager.pending_request(thread_id),
    )


@router.delete("/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(db: DB, turns: Turns, thread_id: str) -> None:
    if turns.is_running(thread_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "this thread has a turn in progress")
    found(await threads.delete(db, thread_id), "thread", thread_id)


def _sse(event: dict[str, Any]) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"


@router.post("/{thread_id}/turns")
async def create_turn(db: DB, turns: Turns, thread_id: str, data: TurnCreate) -> StreamingResponse:
    """Send a message. Streams `text/event-stream` events until the turn ends:
    `turn_started`, `text` (delta), `tool_call`, `tool_result` (with `arguments` when only known at the end), `context` (tokens after
    each model call), `user_request`,
    `user_request_closed`, `turn_finished` (status, error, usage, changes). The turn
    keeps running if the client disconnects."""
    found(await threads.get(db, thread_id), "thread", thread_id)
    try:
        events = await turns.start(thread_id, data.message, data.origin)
    except TurnInProgress:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "this thread already has a turn in progress"
        ) from None
    except LLMNotConfigured as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None

    async def body() -> AsyncGenerator[str, None]:
        async for event in events:
            yield _sse(event)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{thread_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_turn(db: DB, turns: Turns, thread_id: str) -> None:
    """Stop the turn in progress, if there is one."""
    found(await threads.get(db, thread_id), "thread", thread_id)
    turns.stop(thread_id)


@router.post("/{thread_id}/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
async def answer_request(
    db: DB, turns: Turns, thread_id: str, request_id: str, body: RequestAnswer
) -> None:
    """Answer a card the agent is waiting on. An approval is approved. A secret is
    stored (or, with no value, only its new hosts approved); the value goes straight to
    the secrets table, never into the thread. 409 if the request isn't waiting any more."""
    found(await threads.get(db, thread_id), "thread", thread_id)
    await turns.answer_request(thread_id, request_id, body.value)


@router.post("/{thread_id}/requests/{request_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_request(db: DB, turns: Turns, thread_id: str, request_id: str) -> None:
    """Decline an approval, or skip a secret."""
    found(await threads.get(db, thread_id), "thread", thread_id)
    turns.cancel_request(thread_id, request_id)


async def _turn_in_thread(db: DB, thread_id: str, turn_id: str) -> Turn:
    found(await threads.get(db, thread_id), "thread", thread_id)
    turn = await threads.get_turn(db, turn_id)
    if turn is None or turn.thread_id != thread_id:
        raise not_found("turn", turn_id)
    return turn


@router.get("/{thread_id}/turns/{turn_id}/changes")
async def list_changes(db: DB, thread_id: str, turn_id: str) -> list[Change]:
    """Everything the turn created, changed or deleted, in order, undone ones included."""
    await _turn_in_thread(db, thread_id, turn_id)
    return await agent_changes.list_for_turn(db, turn_id)


@router.post("/{thread_id}/turns/{turn_id}/undo")
async def undo(
    db: DB, turns: Turns, runner: AutomationRunner, thread_id: str, turn_id: str
) -> UndoResult:
    """Undo the turn's changes, latest first. Anything edited since is skipped and
    listed with the reason. 409 while the thread has a turn in progress."""
    await _turn_in_thread(db, thread_id, turn_id)
    if turns.is_running(thread_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "this thread has a turn in progress")
    return await undo_turn(db, runner, turn_id)
