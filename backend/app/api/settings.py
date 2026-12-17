"""App-wide settings the user edits in the web app."""

from datetime import datetime

from fastapi import APIRouter

from app.db import settings
from app.models import QuietHours, QuietHoursStatus, TimezoneSetting, TimezoneStatus
from app.runtime import clock

from .deps import DB

router = APIRouter(prefix="/settings", tags=["settings"])


async def _status(db) -> QuietHoursStatus:
    quiet = await settings.quiet_hours(db)
    return QuietHoursStatus(**quiet.model_dump(), active=quiet.contains(datetime.now()))


@router.get("/quiet-hours")
async def get_quiet_hours(db: DB) -> QuietHoursStatus:
    return await _status(db)


@router.put("/quiet-hours")
async def put_quiet_hours(db: DB, data: QuietHours) -> QuietHoursStatus:
    await settings.set_quiet_hours(db, data)
    return await _status(db)


async def _timezone(db) -> TimezoneStatus:
    return TimezoneStatus(
        timezone=await settings.timezone(db),
        effective=clock.current_timezone(),
        now=datetime.now().astimezone().isoformat(),
    )


@router.get("/timezone")
async def get_timezone(db: DB) -> TimezoneStatus:
    return await _timezone(db)


@router.put("/timezone")
async def put_timezone(db: DB, data: TimezoneSetting) -> TimezoneStatus:
    await settings.set_timezone(db, data.timezone)
    clock.apply_timezone(data.timezone)
    return await _timezone(db)
