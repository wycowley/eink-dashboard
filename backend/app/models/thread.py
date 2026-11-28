"""Agent threads: a stored conversation, made of turns, made of model items."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .common import Model, Stored
from .user_request import UserRequest
from .usage import UsageTotals

TurnStatus = Literal["running", "completed", "failed", "cancelled"]


class ThreadCreate(Model):
    # Left empty, the first message becomes the title.
    title: str = Field(default="", max_length=200)


class Thread(ThreadCreate, Stored):
    pass


class TurnCreate(Model):
    message: str = Field(min_length=1)
    # The web app's address, e.g. "http://eink.local". Sign-ins come back to it.
    origin: str | None = Field(default=None, pattern=r"^https?://[^/?#@\s]+$")


class Turn(Model):
    id: str
    thread_id: str
    status: TurnStatus
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    usage: UsageTotals = Field(default_factory=UsageTotals)
    # Its changes not yet undone. Filled in by GET /threads/{id}.
    changes: int = 0


class ThreadItem(Model):
    id: int
    turn_id: str
    # A Responses API item, exactly as sent to or received from the model.
    item: dict[str, Any]
    created_at: datetime


class ThreadDetail(Thread):
    turns: list[Turn]
    items: list[ThreadItem]
    usage: UsageTotals
    # Size of the most recent model call's context.
    context_tokens: int
    # The context is large enough that a new thread would work better.
    suggest_new_thread: bool
    # The size at which a new thread is suggested.
    context_nudge_tokens: int
    # A running turn waiting for the user to answer a card in the chat.
    pending_request: UserRequest | None = None
