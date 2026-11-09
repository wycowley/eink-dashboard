"""Automations. Run status fields (`status`, `last_run_*`) are written by the runtime, not here."""

from fastapi import APIRouter, HTTPException, status

from app.db import automations, state
from app.db.database import Database
from app.models import Automation, AutomationCreate
from app.models.automation import OnChangeSchedule
from app.runtime.scheduler import Runner, can_trigger
from app.runtime.triggers import find_cycle

from .deps import DB, AutomationRunner
from .errors import UNPROCESSABLE, found

router = APIRouter(prefix="/automations", tags=["automations"])


@router.get("")
async def list_automations(db: DB, enabled_only: bool = False) -> list[Automation]:
    return await automations.list_all(db, enabled_only=enabled_only)


async def _check_no_cycle(db: Database, data: AutomationCreate, replacing: str | None) -> None:
    existing = await automations.list_all(db)
    if cycle := find_cycle(data, existing, replacing=replacing):
        raise HTTPException(
            UNPROCESSABLE,
            "these automations would trigger each other forever: " + " → ".join(cycle),
        )


async def _start_if_inputs_exist(db: Database, runner: Runner, automation: Automation) -> None:
    schedule = automation.schedule
    if not isinstance(schedule, OnChangeSchedule) or not can_trigger(automation):
        return
    for key in schedule.keys:
        if await state.get(db, key) is not None:
            runner.trigger(automation.id)
            return


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_automation(db: DB, runner: AutomationRunner, data: AutomationCreate) -> Automation:
    await _check_no_cycle(db, data, replacing=None)
    automation = await automations.create(db, data)
    await _start_if_inputs_exist(db, runner, automation)
    return automation


@router.get("/{automation_id}")
async def get_automation(db: DB, automation_id: str) -> Automation:
    return found(await automations.get(db, automation_id), "automation", automation_id)


@router.put("/{automation_id}")
async def update_automation(
    db: DB, runner: AutomationRunner, automation_id: str, data: AutomationCreate
) -> Automation:
    """Full replace of the user-editable fields (including `enabled`)."""
    found(await automations.get(db, automation_id), "automation", automation_id)
    await _check_no_cycle(db, data, replacing=automation_id)
    automation = found(await automations.update(db, automation_id, data), "automation", automation_id)
    await _start_if_inputs_exist(db, runner, automation)
    return automation


@router.delete("/{automation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation(db: DB, automation_id: str) -> None:
    found(await automations.delete(db, automation_id), "automation", automation_id)


@router.post("/{automation_id}/run")
async def run_automation(db: DB, runner: AutomationRunner, automation_id: str) -> Automation:
    """Run now, regardless of schedule or `enabled`, and return the automation with
    its run result. A failed run is still a 200: see `last_run_status`/`last_error`."""
    automation = found(await automations.get(db, automation_id), "automation", automation_id)
    await runner.run(automation)
    return await automations.get(db, automation_id)
