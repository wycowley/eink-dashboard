"""Screens' own fields. Their layouts live in `placements.py`.

`update()` never touches placements; edit those through `placements`. Reads
return each screen with its placements attached, in draw order.
"""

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
    """Creates the screen and its initial placements in one transaction."""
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
    rows = await db.fetchall(sql + " ORDER BY priority DESC, name")
    by_screen = await placements.list_for_screens(db, [r["id"] for r in rows])
    return [_row_to_screen(r, by_screen[r["id"]]) for r in rows]


async def update(db: Database, screen_id: str, changes: ScreenUpdate) -> Screen | None:
    """Apply only the fields set in `changes`. Placements are left alone."""
    # Every screen column is NOT NULL, so None always means "leave unchanged".
    fields = changes.model_dump(exclude_none=True)
    if "rules" in fields:
        fields["rules"] = to_json(fields["rules"])
    if "enabled" in fields:
        fields["enabled"] = int(fields["enabled"])
    fields["updated_at"] = now()

    # Column names come from the ScreenUpdate model, never from user input.
    assignments = ", ".join(f"{col} = ?" for col in fields)
    count = await db.execute(
        f"UPDATE screens SET {assignments} WHERE id = ?", (*fields.values(), screen_id)
    )
    return await get(db, screen_id) if count else None


async def delete(db: Database, screen_id: str) -> bool:
    """Deletes the screen and (via cascade) its placements; the widgets remain."""
    return await db.execute("DELETE FROM screens WHERE id = ?", (screen_id,)) > 0
