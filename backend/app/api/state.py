"""Dashboard state. Mostly written by automations; the user can inspect it and
set or clear values by hand (e.g. a manual note, or to test a screen)."""

from typing import Any

from fastapi import APIRouter, status

from app.db import state
from app.models import StateEntry
from app.models.common import Model

from .deps import DB, AutomationRunner
from .errors import found

router = APIRouter(prefix="/state", tags=["state"])

USER_SOURCE = "user"


class StateWrite(Model):
    value: Any


@router.get("")
async def list_state(db: DB, prefix: str | None = None) -> list[StateEntry]:
    return await state.list_all(db, prefix=prefix)


@router.get("/{key}")
async def get_state(db: DB, key: str) -> StateEntry:
    return found(await state.get(db, key), "state key", key)


@router.put("/{key}")
async def set_state(db: DB, runner: AutomationRunner, key: str, body: StateWrite) -> StateEntry:
    if await state.write(db, key, body.value, source=USER_SOURCE):
        await runner.notify_changed([key])
    return await state.get(db, key)


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_state(db: DB, key: str) -> None:
    found(await state.delete(db, key), "state key", key)
