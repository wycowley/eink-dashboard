"""Dashboard state written by hand (the web app, later the agent). Automations
write their own output through the runtime, not here."""

from typing import Any

from app.db import state
from app.db.database import Database
from app.models import StateEntry
from app.runtime.scheduler import Runner

from .errors import NotFound
from .journal import Journal, record

USER_SOURCE = "user"


async def get(db: Database, key: str) -> StateEntry:
    entry = await state.get(db, key)
    if entry is None:
        raise NotFound("state key", key)
    return entry


async def set(
    db: Database,
    runner: Runner,
    key: str,
    value: Any,
    *,
    source: str = USER_SOURCE,
    journal: Journal | None = None,
) -> StateEntry:
    """Starts the `on_change` automations watching `key` if the value changed."""
    before = await state.get(db, key)
    changed = await state.write(db, key, value, source=source)
    entry = await get(db, key)
    if changed:
        await record(journal, "state", key, before, entry)
        await runner.notify_changed([key])
    return entry


async def delete(db: Database, key: str, *, journal: Journal | None = None) -> None:
    before = await get(db, key)
    if not await state.delete(db, key):
        raise NotFound("state key", key)
    await record(journal, "state", key, before, None)
