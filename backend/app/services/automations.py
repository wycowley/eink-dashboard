"""Automations. Run status fields (`status`, `last_run_*`) are written by the runtime, not here."""

from app.db import automations, state, tools
from app.db.database import Database
from app.models import Automation, AutomationCreate
from app.models.automation import AutomationPatch, OnChangeSchedule
from app.runtime.scheduler import Runner, can_trigger
from app.runtime.triggers import find_cycle

from .errors import NotFound, TriggerCycle, UnknownTool
from .journal import Journal, record


async def check_no_cycle(db: Database, data: AutomationCreate, replacing: str | None) -> None:
    existing = await automations.list_all(db)
    if cycle := find_cycle(data, existing, replacing=replacing):
        raise TriggerCycle(cycle)


async def check_tool_exists(db: Database, name: str) -> None:
    if await tools.get_by_name(db, name) is None:
        raise UnknownTool(name)


async def start_if_inputs_exist(db: Database, runner: Runner, automation: Automation) -> None:
    schedule = automation.schedule
    if not isinstance(schedule, OnChangeSchedule) or not can_trigger(automation):
        return
    for key in schedule.keys:
        if await state.get(db, key) is not None:
            runner.trigger(automation.id)
            return


async def get(db: Database, automation_id: str) -> Automation:
    automation = await automations.get(db, automation_id)
    if automation is None:
        raise NotFound("automation", automation_id)
    return automation


async def create(
    db: Database,
    runner: Runner,
    data: AutomationCreate,
    *,
    automation_id: str | None = None,
    journal: Journal | None = None,
    trigger: bool = True,
) -> Automation:
    """`automation_id`: the id it was approved under."""
    await check_tool_exists(db, data.tool)
    await check_no_cycle(db, data, replacing=None)
    automation = await automations.create(db, data, automation_id=automation_id)
    await record(journal, "automation", automation.id, None, automation)
    if trigger:
        await start_if_inputs_exist(db, runner, automation)
    return automation


async def update(
    db: Database,
    runner: Runner,
    automation_id: str,
    data: AutomationCreate,
    *,
    journal: Journal | None = None,
) -> Automation:
    """Full replace of the user-editable fields (including `enabled`)."""
    before = await get(db, automation_id)
    await check_tool_exists(db, data.tool)
    await check_no_cycle(db, data, replacing=automation_id)
    automation = await automations.update(db, automation_id, data)
    if automation is None:
        raise NotFound("automation", automation_id)
    await record(journal, "automation", automation_id, before, automation)
    await start_if_inputs_exist(db, runner, automation)
    return automation


async def patch(
    db: Database,
    runner: Runner,
    automation_id: str,
    changes: AutomationPatch,
    *,
    journal: Journal | None = None,
) -> Automation:
    """Change only the fields set in `changes`."""
    data = patched(await get(db, automation_id), changes)
    return await update(db, runner, automation_id, data, journal=journal)


def patched(current: Automation, changes: AutomationPatch) -> AutomationCreate:
    fields = current.model_dump(include=set(AutomationCreate.model_fields))
    fields.update(changes.model_dump(exclude_unset=True))
    return AutomationCreate.model_validate(fields)


async def delete(db: Database, automation_id: str, *, journal: Journal | None = None) -> None:
    before = await get(db, automation_id)
    if not await automations.delete(db, automation_id):
        raise NotFound("automation", automation_id)
    await record(journal, "automation", automation_id, before, None)


async def run(db: Database, runner: Runner, automation_id: str) -> Automation:
    """Run now, regardless of schedule or `enabled`, and return the automation with
    its run result. A failed run is not an error: see `last_run_status`/`last_error`."""
    await runner.run(await get(db, automation_id))
    return await get(db, automation_id)
