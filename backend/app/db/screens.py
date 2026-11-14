"""Screens' own fields. Layouts live in `placements.py`; reads attach them in draw order."""

from app.models import Placement, Screen, ScreenCreate, ScreenUpdate

from . import placements
from .database import Database, from_json, new_id, now, to_json


def _row_to_screen(row, screen_placements: list[Placement]) -> Screen:
    return Screen(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        placements=screen_placements,
        rules=from_json(row["rules"]),
        priority=row["priority"],
        enabled=bool(row["enabled"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(db: Database, data: ScreenCreate) -> Screen:
    screen_id, ts = new_id(), now()
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO screens (id, name, description, rules, priority, enabled, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                screen_id,
                data.name,
                data.description,
                to_json(data.rules.model_dump()),
                data.priority,
                int(data.enabled),
                ts,
                ts,
            ),
        )
        await placements.insert(conn, screen_id, data.placements)
    return await get(db, screen_id)


async def restore(db: Database, screen: Screen) -> Screen:
    """Put a screen and its whole layout back as they were, keeping every id (undo).
    Raises UnknownWidget if a placement's widget no longer exists."""
    async with db.transaction() as conn:
        # Upsert, not REPLACE: deleting the row would cascade to its placements.
        await conn.execute(
            "INSERT INTO screens (id, name, description, rules, priority, enabled, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
            "description = excluded.description, rules = excluded.rules, "
            "priority = excluded.priority, enabled = excluded.enabled, "
            "updated_at = excluded.updated_at",
            (
                screen.id,
                screen.name,
                screen.description,
                to_json(screen.rules.model_dump()),
                screen.priority,
                int(screen.enabled),
                screen.created_at.isoformat(),
                screen.updated_at.isoformat(),
            ),
        )
        await conn.execute("DELETE FROM placements WHERE screen_id = ?", (screen.id,))
        await placements.insert_existing(conn, screen.id, screen.placements)
    return await get(db, screen.id)


async def get(db: Database, screen_id: str) -> Screen | None:
    row = await db.fetchone("SELECT * FROM screens WHERE id = ?", (screen_id,))
    if not row:
        return None
    by_screen = await placements.list_for_screens(db, [screen_id])
    return _row_to_screen(row, by_screen[screen_id])


async def list_all(db: Database, *, enabled_only: bool = False) -> list[Screen]:
    sql = "SELECT * FROM screens"
    if enabled_only:
        sql += " WHERE enabled = 1"
    rows = await db.fetchall(sql + " ORDER BY enabled DESC, priority DESC, name")
    by_screen = await placements.list_for_screens(db, [r["id"] for r in rows])
    return [_row_to_screen(r, by_screen[r["id"]]) for r in rows]


async def update(db: Database, screen_id: str, changes: ScreenUpdate) -> Screen | None:
    """Placements are left alone."""
    # Every column is NOT NULL, so None means "unchanged".
    fields = changes.model_dump(exclude_none=True)
    if "rules" in fields:
        fields["rules"] = to_json(fields["rules"])
    if "enabled" in fields:
        fields["enabled"] = int(fields["enabled"])
    fields["updated_at"] = now()

    # Column names come from ScreenUpdate, never user input.
    assignments = ", ".join(f"{col} = ?" for col in fields)
    count = await db.execute(
        f"UPDATE screens SET {assignments} WHERE id = ?", (*fields.values(), screen_id)
    )
    return await get(db, screen_id) if count else None


async def delete(db: Database, screen_id: str) -> bool:
    """Cascades to placements; widgets remain."""
    return await db.execute("DELETE FROM screens WHERE id = ?", (screen_id,)) > 0
