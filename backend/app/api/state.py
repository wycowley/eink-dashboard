"""Dashboard state. Mostly written by automations; the user can inspect it and
set or clear values by hand (e.g. a manual note, or to test a screen). Logic
lives in `services/state.py`."""

from typing import Any

from fastapi import APIRouter, status

from app.db import state
from app.models import StateEntry
from app.models.common import Model
from app.services import state as service

from .deps import DB, AutomationRunner

router = APIRouter(prefix="/state", tags=["state"])


class StateWrite(Model):
    value: Any


@router.get("")
async def list_state(db: DB, prefix: str | None = None) -> list[StateEntry]:
    return await state.list_all(db, prefix=prefix)


@router.get("/{key}")
async def get_state(db: DB, key: str) -> StateEntry:
    return await service.get(db, key)


@router.put("/{key}")
async def set_state(db: DB, runner: AutomationRunner, key: str, body: StateWrite) -> StateEntry:
    return await service.set(db, runner, key, body.value)


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_state(db: DB, key: str) -> None:
    await service.delete(db, key)
