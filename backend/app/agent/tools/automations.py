"""Tools of the `automations` skill: reads and edits."""

import json
from typing import Any

from pydantic import Field

from app.db import automations, namespaces, state, tools
from app.models import AutomationCreate
from app.models.automation import AutomationPatch
from app.models.common import Model
from app.services import automations as service
from app.services.undo import undo_turn

from .base import AgentTool, ToolContext
from .read import IdInput, NoInput

MAX_VALUE_CHARS = 4_000


class UpdateAutomationInput(Model):
    id: str
    changes: AutomationPatch = Field(description="Only the fields to change.")


async def _list_automations(ctx: ToolContext, data: NoInput) -> list[dict[str, Any]]:
    return [
        a.model_dump(
            mode="json",
            include={
                "id", "name", "schedule", "tool", "output_key", "enabled", "status",
                "last_run_at", "last_run_status", "last_error",
            },
        )
        for a in await automations.list_all(ctx.db)
    ]


async def _get_automation(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    return (await service.get(ctx.db, data.id)).model_dump(mode="json")


async def _list_tools(ctx: ToolContext, data: NoInput) -> list[dict[str, Any]]:
    namespace_names = {n.id: n.name for n in await namespaces.list_all(ctx.db)}
    return [
        {
            "name": t.name,
            "description": t.description,
            "namespace": namespace_names.get(t.namespace_id),
            "input_schema": t.input_schema,
            "output_schema": t.output_schema,
        }
        for t in await tools.list_all(ctx.db)
    ]


async def _create(ctx: ToolContext, data: AutomationCreate) -> dict[str, Any]:
    automation = await service.create(ctx.db, ctx.runner, data, journal=ctx.journal)
    return automation.model_dump(mode="json")


async def _update(ctx: ToolContext, data: UpdateAutomationInput) -> dict[str, Any]:
    automation = await service.patch(
        ctx.db, ctx.runner, data.id, data.changes, journal=ctx.journal
    )
    return automation.model_dump(mode="json")


async def _delete(ctx: ToolContext, data: IdInput) -> str:
    await service.delete(ctx.db, data.id, journal=ctx.journal)
    return "deleted"


async def _run(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    automation = await service.run(ctx.db, ctx.runner, data.id)
    result: dict[str, Any] = {
        "status": automation.last_run_status,
        "error": automation.last_error,
        "output_key": automation.output_key,
    }
    entry = await state.get(ctx.db, automation.output_key)
    if automation.last_run_status == "ok" and entry is not None:
        value = json.dumps(entry.value, default=str)
        if len(value) > MAX_VALUE_CHARS:
            value = value[:MAX_VALUE_CHARS] + " [truncated]"
        result["value"] = value
    return result


async def _undo(ctx: ToolContext, data: NoInput) -> dict[str, Any]:
    result = await undo_turn(ctx.db, ctx.runner, ctx.journal.turn_id)

    def describe(change) -> str:
        name = (change.after or change.before).get("name", change.entity_id)
        return f"{change.kind} {change.entity} {name!r}"

    return {
        "undone": [describe(c) for c in result.undone],
        "skipped": [{"change": describe(s.change), "reason": s.reason} for s in result.skipped],
    }


AUTOMATION_TOOLS = [
    AgentTool(
        name="list_automations",
        description=(
            "List the user's automations: id, name, schedule, the tool each one calls, "
            "the state key it writes, whether it is enabled, and how its last run went."
        ),
        input_model=NoInput,
        handler=_list_automations,
    ),
    AgentTool(
        name="get_automation",
        description="One automation in full, including the inputs it passes to its tool.",
        input_model=IdInput,
        handler=_get_automation,
    ),
    AgentTool(
        name="list_tools",
        description=(
            "List every tool an automation can call, with the inputs it takes and the "
            "shape of what it returns. Includes `llm_transform`."
        ),
        input_model=NoInput,
        handler=_list_tools,
    ),
    AgentTool(
        name="create_automation",
        description=(
            "Create an automation. If it triggers on a state change and that state "
            "already exists, it runs right away."
        ),
        input_model=AutomationCreate,
        handler=_create,
    ),
    AgentTool(
        name="update_automation",
        description=(
            "Change some fields of an automation and leave the rest. Use "
            '`{"enabled": false}` to pause one.'
        ),
        input_model=UpdateAutomationInput,
        handler=_update,
    ),
    AgentTool(
        name="delete_automation",
        description="Delete an automation. The state it wrote stays.",
        input_model=IdInput,
        handler=_delete,
    ),
    AgentTool(
        name="run_automation",
        description=(
            "Run an automation now and wait for it. Returns the run status, the error "
            "if it failed, and the value it wrote to state."
        ),
        input_model=IdInput,
        handler=_run,
    ),
    AgentTool(
        name="undo_changes",
        description=(
            "Undo everything you created, changed or deleted so far in this turn. Use "
            "it when an attempt didn't work, before trying another way."
        ),
        input_model=NoInput,
        handler=_undo,
    ),
]
