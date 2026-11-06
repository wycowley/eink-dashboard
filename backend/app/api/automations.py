"""Automations. Run status fields (`status`, `last_run_*`) are written by the runtime, not here."""

from fastapi import APIRouter, status

from app.db import automations
from app.models import Automation, AutomationCreate

from .deps import DB, AutomationRunner
from .errors import found

router = APIRouter(prefix="/automations", tags=["automations"])


@router.get("")
async def list_automations(db: DB, enabled_only: bool = False) -> list[Automation]:
    return await automations.list_all(db, enabled_only=enabled_only)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_automation(db: DB, data: AutomationCreate) -> Automation:
    return await automations.create(db, data)


@router.get("/{automation_id}")
async def get_automation(db: DB, automation_id: str) -> Automation:
    return found(await automations.get(db, automation_id), "automation", automation_id)


@router.put("/{automation_id}")
async def update_automation(db: DB, automation_id: str, data: AutomationCreate) -> Automation:
    """Full replace of the user-editable fields (including `enabled`)."""
    return found(await automations.update(db, automation_id, data), "automation", automation_id)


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
