"""Read-only tools that are always available. Other reads belong to a skill."""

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
        description='Only keys starting with this, e.g. "weather." Omit to read everything.',
    )


async def _read_state(ctx: ToolContext, data: ReadStateInput) -> list[dict]:
    entries = await state.list_all(ctx.db, prefix=data.prefix)
    return [e.model_dump(mode="json") for e in entries]


READ_TOOLS = [
    AgentTool(
        name="read_state",
        description=(
            "Read dashboard state: the data the display's screens show, written by the "
            "user's automations (weather, calendar, summaries, ...). Returns each key with "
            "its value, when it last changed, and `stale` if its automation is failing."
        ),
        input_model=ReadStateInput,
        handler=_read_state,
    ),
]
