"""`undo_changes`: shared by every skill that edits."""

from typing import Any

from app.services.undo import undo_turn

from .base import AgentTool, ToolContext
from .read import NoInput


async def _undo(ctx: ToolContext, data: NoInput) -> dict[str, Any]:
    result = await undo_turn(ctx.db, ctx.runner, ctx.journal.turn_id)

    def describe(change) -> str:
        name = (change.after or change.before).get("name", change.entity_id)
        return f"{change.kind} {change.entity} {name!r}"

    return {
        "undone": [describe(c) for c in result.undone],
        "skipped": [{"change": describe(s.change), "reason": s.reason} for s in result.skipped],
    }


UNDO_CHANGES = AgentTool(
    name="undo_changes",
    description=(
        "Undo everything you created, changed or deleted so far in this turn. Use "
        "it when an attempt didn't work, before trying another way."
    ),
    input_model=NoInput,
    handler=_undo,
)
