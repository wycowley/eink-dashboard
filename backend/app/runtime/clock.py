"""Built-in `time.*` state, in local time, so screens and automations can use the time."""

from datetime import datetime
from typing import Any

from app.db import state as state_repo
from app.db.database import Database

SOURCE = "system.clock"


def time_values(now: datetime) -> dict[str, Any]:
    return {
        "time.minute": now.minute,
        "time.hour": now.hour,
        "time.date": now.date().isoformat(),
        # 0 = Monday.
        "time.weekday": now.weekday(),
    }


async def write_time(db: Database, now: datetime) -> list[str]:
    """Returns the keys that changed."""
    changed = []
    for key, value in time_values(now).items():
        if await state_repo.write(db, key, value, source=SOURCE):
            changed.append(key)
    return changed
