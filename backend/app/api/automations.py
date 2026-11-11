"""Automations. Logic lives in `services/automations.py`."""

from fastapi import APIRouter, status

from app.db import automations
from app.models import Automation, AutomationCreate
from app.services import automations as service

from .deps import DB, AutomationRunner

router = APIRouter(prefix="/automations", tags=["automations"])


@router.get("")
async def list_automations(db: DB, enabled_only: bool = False) -> list[Automation]:
    return await automations.list_all(db, enabled_only=enabled_only)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_automation(db: DB, runner: AutomationRunner, data: AutomationCreate) -> Automation:
    return await service.create(db, runner, data)


@router.get("/{automation_id}")
async def get_automation(db: DB, automation_id: str) -> Automation:
    return await service.get(db, automation_id)


@router.put("/{automation_id}")
async def update_automation(
    db: DB, runner: AutomationRunner, automation_id: str, data: AutomationCreate
) -> Automation:
    """Full replace of the user-editable fields (including `enabled`)."""
    return await service.update(db, runner, automation_id, data)


@router.delete("/{automation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation(db: DB, automation_id: str) -> None:
    await service.delete(db, automation_id)


@router.post("/{automation_id}/run")
async def run_automation(db: DB, runner: AutomationRunner, automation_id: str) -> Automation:
    """A failed run is still a 200: see `last_run_status`/`last_error`."""
    return await service.run(db, runner, automation_id)
