"""Built-in `time.*` state, in local time, so screens and automations can use the time.

Local time is the timezone the user picks in settings (else the system's), applied to the
whole process through `TZ`, so every `datetime.now()` and `.astimezone()` follows it.
"""

import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.db import state as state_repo
from app.db.database import Database

SOURCE = "system.clock"

_SYSTEM_TZ = os.environ.get("TZ")


def apply_timezone(name: str | None) -> None:
    """Make `name` (an IANA zone like "America/Denver") local time; None restores the system's."""
    if name:
        os.environ["TZ"] = name
    elif _SYSTEM_TZ is not None:
        os.environ["TZ"] = _SYSTEM_TZ
    else:
        os.environ.pop("TZ", None)
    time.tzset()


def current_timezone() -> str | None:
    """The IANA name of local time, if it can be found."""
    if name := os.environ.get("TZ"):
        return name.removeprefix(":")
    localtime = Path("/etc/localtime")
    if localtime.is_symlink():
        target = str(localtime.resolve())
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    with_name = Path("/etc/timezone")
    if with_name.is_file():
        return with_name.read_text().strip() or None
    return None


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
