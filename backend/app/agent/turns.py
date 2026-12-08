"""Starts agent turns as background tasks and streams their events.

A turn keeps running if the browser disconnects; its items are in the thread.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.auth.callbacks import OAuthCallbacks
from app.config import Settings
from app.db import agent_changes, llm_calls, secrets, threads
from app.db.database import Database
from app.llm.client import API_KEY_SECRETS, LLMProvider, get_provider
from app.llm.usage import Caller, calling_as
from app.models import RequestResult, SecretRequest, SignInRequest, Turn, UserRequest
from app.runtime.scheduler import Runner
from app.services import approvals as approval_service
from app.services import connections as connection_service
from app.services.errors import UserRequestError
from app.services.journal import Journal

from .loop import run_turn
from .skills import LOAD_SKILL
from .tools import READ_TOOLS, AgentTool, ToolContext
from .tools.code import RUN_CODE
from .user_tools import load_user_tools

log = logging.getLogger(__name__)

TITLE_CHARS = 60

# Always available, in every thread. Skills add their own tools once loaded.
BASE_TOOLS: list[AgentTool] = [*READ_TOOLS, RUN_CODE, LOAD_SKILL]


class TurnInProgress(Exception):
    pass


class LLMNotConfigured(Exception):
    pass


@dataclass
class _Pending:
    thread_id: str
    turn_id: str
    request: UserRequest
    answer: asyncio.Future[RequestResult]


def _title(message: str) -> str:
    text = " ".join(message.split())
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1] + "…"


class TurnManager:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        runner: Runner,
        oauth_callbacks: OAuthCallbacks | None = None,
    ):
        self._db = db
        self._settings = settings
        self._runner = runner
        self._oauth_callbacks = oauth_callbacks or OAuthCallbacks()
        # By thread id: one turn at a time per thread.
        self._tasks: dict[str, asyncio.Task] = {}
        # By request id: turns waiting for the user to answer a card.
        self._pending: dict[str, _Pending] = {}

    def is_running(self, thread_id: str) -> bool:
        return thread_id in self._tasks

    async def start(
        self, thread_id: str, message: str, origin: str | None = None
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Returns the turn's event stream. Raises before anything is started. `origin` is
        the web app's address, where a sign-in comes back to."""
        provider = self._settings.llm_provider
        secret_name = API_KEY_SECRETS[provider]
        api_key = await secrets.find(self._db, secret_name)
        if api_key is None:
            raise LLMNotConfigured(
                f"no {provider} API key yet: add a connection with the secret {secret_name!r}"
            )
        llm = get_provider(provider, api_key=api_key, model=self._settings.llm_model)

        # No awaits between this check and registering the task.
        if self.is_running(thread_id):
            raise TurnInProgress(thread_id)
        events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        task = asyncio.create_task(self._run(thread_id, message, origin, llm, api_key, events))
        self._tasks[thread_id] = task
        task.add_done_callback(lambda done: self._release(thread_id, done))
        return self._stream(events)

    def _release(self, thread_id: str, task: asyncio.Task) -> None:
        if self._tasks.get(thread_id) is task:
            del self._tasks[thread_id]

    @staticmethod
    async def _stream(
        events: asyncio.Queue[dict[str, Any] | None],
    ) -> AsyncGenerator[dict[str, Any], None]:
        while (event := await events.get()) is not None:
            yield event

    async def _run(
        self,
        thread_id: str,
        message: str,
        origin: str | None,
        llm: LLMProvider,
        api_key: str,
        events: asyncio.Queue[dict[str, Any] | None],
    ) -> None:
        try:
            thread = await threads.get(self._db, thread_id)
            if not thread.title:
                await threads.set_title(self._db, thread_id, _title(message))
            turn = await threads.start_turn(self._db, thread_id)
        except BaseException:
            await events.put(None)
            raise
        await events.put({"type": "turn_started", "turn_id": turn.id})

        status, error = "completed", None
        try:
            user_tools = await load_user_tools(
                self._db, timeout=self._settings.automation_timeout_seconds
            )
            with calling_as(Caller("agent", thread_id=turn.thread_id, turn_id=turn.id)):
                await run_turn(
                    db=self._db,
                    llm=llm,
                    thread_id=turn.thread_id,
                    turn_id=turn.id,
                    message=message,
                    tools=BASE_TOOLS,
                    ctx=ToolContext(
                        db=self._db,
                        runner=self._runner,
                        journal=Journal(self._db, turn.id),
                        ask_user=self._asker(turn, events.put),
                        relay_url=self._settings.oauth_relay_url,
                        origin=origin,
                        oauth_callbacks=self._oauth_callbacks,
                    ),
                    emit=events.put,
                    max_steps=self._settings.agent_max_steps,
                    user_tools=user_tools,
                )
        except asyncio.CancelledError:
            status, error = "cancelled", "stopped"
        except Exception as exc:
            log.exception("agent turn %s failed", turn.id)
            status = "failed"
            error = f"{type(exc).__name__}: {exc}".replace(api_key, "***")

        # Shielded so a cancelled turn is still closed out.
        await asyncio.shield(self._finish(turn, status, error, events, asyncio.current_task()))

    async def _finish(
        self,
        turn: Turn,
        status: str,
        error: str | None,
        events: asyncio.Queue[dict[str, Any] | None],
        task: asyncio.Task,
    ) -> None:
        try:
            await threads.finish_turn(self._db, turn.id, status, error=error)
            usage = (await llm_calls.turn_totals(self._db, turn.thread_id)).get(turn.id)
            changes = await agent_changes.list_for_turn(self._db, turn.id, include_undone=False)
            # Before the event, so the client can send the next message right away.
            self._release(turn.thread_id, task)
            await events.put(
                {
                    "type": "turn_finished",
                    "turn_id": turn.id,
                    "status": status,
                    "error": error,
                    "usage": usage.model_dump() if usage else None,
                    # What the turn created, changed or deleted, for the change list and Undo.
                    "changes": [c.model_dump(mode="json") for c in changes],
                }
            )
        finally:
            await events.put(None)

    # --- cards the agent asks the user to answer -------------------------------

    def _asker(
        self, turn: Turn, emit: Callable[[dict[str, Any]], Awaitable[None]]
    ) -> Callable[[UserRequest], Awaitable[RequestResult]]:
        async def ask(request: UserRequest) -> RequestResult:
            answer: asyncio.Future[RequestResult] = asyncio.get_running_loop().create_future()
            self._pending[request.id] = _Pending(turn.thread_id, turn.id, request, answer)
            result: RequestResult = "timed_out"
            try:
                await emit({"type": "user_request", "request": request.model_dump(mode="json")})
                result = await asyncio.wait_for(
                    answer, self._settings.user_request_timeout_seconds
                )
            except TimeoutError:
                pass
            finally:
                del self._pending[request.id]
                await emit({"type": "user_request_closed", "id": request.id, "result": result})
            return result

        return ask

    def pending_request(self, thread_id: str) -> UserRequest | None:
        for pending in self._pending.values():
            if pending.thread_id == thread_id:
                return pending.request
        return None

    def _waiting(self, thread_id: str, request_id: str) -> _Pending:
        pending = self._pending.get(request_id)
        if pending is None or pending.thread_id != thread_id or pending.answer.done():
            raise UserRequestError("this request is no longer waiting for an answer")
        return pending

    async def answer_request(self, thread_id: str, request_id: str, value: str | None) -> None:
        """Approve, or for a secret, store it and allow its hosts. Then the turn goes on.
        A secret's value never enters the thread."""
        pending = self._waiting(thread_id, request_id)
        request = pending.request
        result: RequestResult = "approved"
        if isinstance(request, SecretRequest):
            if value is None and not request.has_value:
                raise UserRequestError("enter the key first")
            await connection_service.set_secret(
                self._db, request.connection_id, request.secret_name, value, add_hosts=request.hosts
            )
            if value is not None:
                result = "saved"
        elif isinstance(request, SignInRequest):
            raise UserRequestError("finish signing in on the provider's page")
        elif value is not None:
            raise UserRequestError("this request doesn't take a value")
        elif request.review is not None:
            await approval_service.record(self._db, request.review, turn_id=pending.turn_id)
        if not pending.answer.done():
            pending.answer.set_result(result)

    def close_sign_in(self, state: str, signed_in: bool) -> None:
        """The relay brought the browser back: close the sign-in card, if one is open."""
        pending = self._pending.get(state)
        if pending and isinstance(pending.request, SignInRequest) and not pending.answer.done():
            pending.answer.set_result("approved" if signed_in else "declined")

    def cancel_request(self, thread_id: str, request_id: str) -> None:
        pending = self._waiting(thread_id, request_id)
        pending.answer.set_result(
            "cancelled" if isinstance(pending.request, SecretRequest) else "declined"
        )

    def stop(self, thread_id: str) -> bool:
        """Cancel the thread's running turn, if any."""
        task = self._tasks.get(thread_id)
        if task is None:
            return False
        task.cancel()
        return True

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
