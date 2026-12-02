"""Read-only tools that are always available. Other reads belong to a skill."""

import json
from typing import Any

from pydantic import Field

from app.db import state
from app.models.common import Model

from .base import AgentTool, ToolContext


class NoInput(Model):
    pass


class IdInput(Model):
    id: str


class ReadStateInput(Model):
    prefix: str | None = Field(
        default=None,
        description='Only keys starting with this, e.g. "weather." Omit to list every key '
        "without its value.",
    )

MAX_VALUE_CHARS = 2_000


def _capped(value: Any) -> Any:
    text = json.dumps(value, default=str)
    if len(text) <= MAX_VALUE_CHARS:
        return value
    return text[:MAX_VALUE_CHARS] + " [truncated]"


async def _read_state(ctx: ToolContext, data: ReadStateInput) -> list[dict]:
    entries = await state.list_all(ctx.db, prefix=data.prefix)
    if data.prefix is None:
        return [e.model_dump(mode="json", include={"key", "updated_at", "stale"}) for e in entries]
    return [
        e.model_dump(mode="json", include={"key", "updated_at", "stale"}) | {"value": _capped(e.value)}
        for e in entries
    ]


READ_TOOLS = [
    AgentTool(
        name="read_state",
        description=(
            "Read dashboard state: the data the display's screens show, written by the "
            "user's automations (weather, calendar, summaries, ...). With no prefix, lists "
            "the keys only; with a prefix, also each value (long ones are cut). Also returns "
            "when each key last changed, and `stale` if its automation is failing."
        ),
        input_model=ReadStateInput,
        handler=_read_state,
    ),
]
