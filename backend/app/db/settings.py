"""App-wide settings, one JSON value per key."""

from app.models import QuietHours

from .database import Database, from_json, now, to_json

QUIET_HOURS = "quiet_hours"
TIMEZONE = "timezone"


async def get(db: Database, key: str):
    """None when never set."""
    row = await db.fetchone("SELECT value FROM settings WHERE key = ?", (key,))
    return from_json(row["value"]) if row else None


async def put(db: Database, key: str, value) -> None:
    await db.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, to_json(value), now()),
    )


async def quiet_hours(db: Database) -> QuietHours:
    value = await get(db, QUIET_HOURS)
    return QuietHours.model_validate(value) if value else QuietHours()


async def set_quiet_hours(db: Database, value: QuietHours) -> None:
    await put(db, QUIET_HOURS, value.model_dump())


async def timezone(db: Database) -> str | None:
    """None when the system's timezone is used."""
    return await get(db, TIMEZONE)


async def set_timezone(db: Database, name: str | None) -> None:
    await put(db, TIMEZONE, name)
