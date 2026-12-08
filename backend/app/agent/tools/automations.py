"""Tools of the `automations` skill: reads and edits."""

import json
from typing import Any

from pydantic import Field

from app.db import automations, state
from app.db.database import new_id
from app.models import Automation, AutomationCreate
from app.models.automation import AutomationPatch, ManualSchedule, OnChangeSchedule
from app.models.common import Model
from app.services import approvals
from app.services import automations as service
from app.tools.images import hide_images

from .base import AgentTool, ToolContext, ask
from .code import waiting_for_approval
from .read import IdInput, NoInput
from .undo import UNDO_CHANGES

MAX_VALUE_CHARS = 4_000
# What create/update send back: the model knows the rest, it just wrote it.
SAVED_FIELDS = {"id", "name", "enabled", "status", "last_run_status", "last_error"}


class CreateAutomationInput(AutomationCreate):
    run_now: bool | None = Field(
        default=None,
        description=(
            "Run once right away and return the output value. Defaults to true for enabled "
            "interval/cron automations (and on_change ones whose watched state already exists), "
            "false for manual or disabled ones. Pass true to force a run or false to skip it."
        ),
    )


class UpdateAutomationInput(Model):
    id: str
    changes: AutomationPatch = Field(description="Only the fields to change.")


async def _list_automations(ctx: ToolContext, data: NoInput) -> list[dict[str, Any]]:
    return [
        a.model_dump(
            mode="json",
            include={
                "id", "name", "description", "schedule", "tool", "output_key", "enabled",
                "status", "last_run_at", "last_run_status", "last_error",
            },
        )
        for a in await automations.list_all(ctx.db)
    ]


async def _get_automation(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    return (await service.get(ctx.db, data.id)).model_dump(mode="json")


async def _should_run_now(ctx: ToolContext, data: CreateAutomationInput) -> bool:
    if data.run_now is not None:
        return data.run_now
    if not data.enabled or isinstance(data.schedule, ManualSchedule):
        return False
    if isinstance(data.schedule, OnChangeSchedule):
        for key in data.schedule.keys:
            if await state.get(ctx.db, key) is not None:
                return True
        return False
    return True


async def _create(ctx: ToolContext, data: CreateAutomationInput) -> dict[str, Any]:
    create_data = AutomationCreate.model_validate(
        data.model_dump(include=set(AutomationCreate.model_fields))
    )
    await service.check_tool_exists(ctx.db, create_data.tool)
    await service.check_no_cycle(ctx.db, create_data, replacing=None)
    automation_id = new_id()
    answer = await _approve(ctx, automation_id, create_data, new=True)
    if answer != "approved":
        return {"result": answer}
    should_run = await _should_run_now(ctx, data)
    automation = await service.create(
        ctx.db,
        ctx.runner,
        create_data,
        automation_id=automation_id,
        journal=ctx.journal,
        trigger=not should_run,
    )
    if should_run:
        ran = await service.run(ctx.db, ctx.runner, automation.id)
        return await _described(ctx, ran) | await _value_preview(ctx, ran)
    return await _described(ctx, automation)


async def _update(ctx: ToolContext, data: UpdateAutomationInput) -> dict[str, Any]:
    current = await service.get(ctx.db, data.id)
    changed = service.patched(current, data.changes)
    await service.check_tool_exists(ctx.db, changed.tool)
    await service.check_no_cycle(ctx.db, changed, replacing=data.id)
    # Pausing never asks.
    if changed.enabled:
        new_prompt = (current.tool, current.inputs) != (changed.tool, changed.inputs)
        answer = await _approve(ctx, data.id, changed, new=new_prompt)
        if answer != "approved":
            return {"result": answer}
    automation = await service.update(
        ctx.db, ctx.runner, data.id, changed, journal=ctx.journal
    )
    return await _described(ctx, automation)


async def _delete(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    await service.delete(ctx.db, data.id, journal=ctx.journal)
    return {"result": "deleted"} | await _waiting(ctx)


async def _request_approval(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    automation = await service.get(ctx.db, data.id)
    answer = await _approve(ctx, automation.id, automation)
    if answer != "approved":
        return {"result": answer}
    waiting = await _waiting(ctx)
    if automation.enabled:
        ctx.runner.trigger(automation.id)
    return {"result": "approved"} | waiting


async def _approve(
    ctx: ToolContext, automation_id: str, data: AutomationCreate, *, new: bool = False
) -> str:
    """"approved" if it may run, asking the user if it needs their approval. `new`: it is
    being created, or its tool or inputs change."""
    request = await approvals.automation_request(ctx.db, automation_id, data)
    if request is None and new:
        request = approvals.transform_request(data)
    return "approved" if request is None else await ask(ctx, request)


async def _waiting(ctx: ToolContext) -> dict[str, Any]:
    names = await waiting_for_approval(ctx)
    return {"automations_waiting_for_approval": names} if names else {}


async def _described(ctx: ToolContext, automation: Automation) -> dict[str, Any]:
    waiting = await _waiting(ctx)
    current = await service.get(ctx.db, automation.id)
    return current.model_dump(mode="json", include=SAVED_FIELDS) | waiting


async def _value_preview(ctx: ToolContext, automation: Automation) -> dict[str, Any]:
    preview: dict[str, Any] = {"output_key": automation.output_key}
    entry = await state.get(ctx.db, automation.output_key)
    if automation.last_run_status == "ok" and entry is not None:
        value = json.dumps(hide_images(entry.value), default=str)
        if len(value) > MAX_VALUE_CHARS:
            value = value[:MAX_VALUE_CHARS] + " [truncated]"
        preview["value"] = value
    return preview


async def _run(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    automation = await service.run(ctx.db, ctx.runner, data.id)
    return {
        "status": automation.last_run_status,
        "error": automation.last_error,
    } | await _value_preview(ctx, automation)


AUTOMATION_TOOLS = [
    AgentTool(
        name="list_automations",
        description=(
            "List the user's automations: id, name, description, schedule, the tool each one "
            "calls, the state key it writes, whether it is enabled, and how its last run went."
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
        name="create_automation",
        description=(
            "Create an automation. By default, runs enabled interval/cron automations (and "
            "on_change ones when watched state exists) right away and returns output_key and "
            "value (pass run_now: false to skip). The user approves one that runs llm_transform "
            "or a code tool with network access first; result: declined or timed_out if they don't."
        ),
        input_model=CreateAutomationInput,
        handler=_create,
    ),
    AgentTool(
        name="update_automation",
        description=(
            "Change some fields of an automation and leave the rest. Use "
            '`{"enabled": false}` to pause one. Returns its id, status and last run.'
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
        name="request_automation_approval",
        description=(
            "Ask the user to approve an automation whose status is needs_approval, because "
            "its code tool, inputs, schedule or the data it reads changed. Then it runs."
        ),
        input_model=IdInput,
        handler=_request_approval,
    ),
    UNDO_CHANGES,
]
