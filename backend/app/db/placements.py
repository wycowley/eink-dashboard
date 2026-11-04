"""Widget placements on screens.

Every function is scoped by `screen_id`, so a placement can only be edited
through the screen it belongs to. Use `add` / `update` / `remove` for a single
drag, resize or targeted agent edit, and `replace` to swap a whole layout
(auto-arrange, undo, an agent building a screen from scratch).

Every change bumps the owning screen's `updated_at`.
"""

import sqlite3

import aiosqlite

from app.models import Placement, PlacementCreate, PlacementUpdate

from .database import Database, from_json, new_id, now, to_json


class UnknownWidget(ValueError):
    """A placement references a widget that doesn't exist."""


# Draw order: lowest z first, ties broken by insertion order.
_ORDER = "ORDER BY z, rowid"


def _row_to_placement(row) -> Placement:
    return Placement(
        id=row["id"],
        widget_id=row["widget_id"],
        x=row["x"],
        y=row["y"],
        w=row["w"],
        h=row["h"],
        z=row["z"],
        when=from_json(row["condition"]),
    )


def _values(p: PlacementCreate) -> tuple:
    return (
        p.widget_id,
        p.x,
        p.y,
        p.w,
        p.h,
        p.z,
        to_json(p.when.model_dump()) if p.when else None,
    )


async def _touch_screen(conn: aiosqlite.Connection, screen_id: str) -> bool:
    """Bump the screen's updated_at. Returns False if the screen doesn't exist."""
    cur = await conn.execute("UPDATE screens SET updated_at = ? WHERE id = ?", (now(), screen_id))
    return cur.rowcount > 0


async def insert(
    conn: aiosqlite.Connection, screen_id: str, placements: list[PlacementCreate]
) -> list[Placement]:
    """Insert within an open transaction. Used by `screens.create` and below."""
    created = [Placement(id=new_id(), **p.model_dump()) for p in placements]
    try:
        await conn.executemany(
            "INSERT INTO placements (id, screen_id, widget_id, x, y, w, h, z, condition) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(p.id, screen_id, *_values(p)) for p in created],
        )
    except sqlite3.IntegrityError as e:
        raise UnknownWidget("a placement references a widget that doesn't exist") from e
    return created


# --- reads ---------------------------------------------------------------------


async def list_for_screens(db: Database, screen_ids: list[str]) -> dict[str, list[Placement]]:
    """Placements for several screens in one query, keyed by screen id, in draw order."""
    if not screen_ids:
        return {}
    rows = await db.fetchall(
        f"SELECT * FROM placements WHERE screen_id IN ({','.join('?' * len(screen_ids))}) "
        + _ORDER,
        screen_ids,
    )
    out: dict[str, list[Placement]] = {sid: [] for sid in screen_ids}
    for r in rows:
        out[r["screen_id"]].append(_row_to_placement(r))
    return out


async def screens_using_widget(db: Database, widget_id: str) -> list[str]:
    """Names of the screens that place this widget."""
    rows = await db.fetchall(
        "SELECT DISTINCT s.name FROM placements p JOIN screens s ON s.id = p.screen_id "
        "WHERE p.widget_id = ? ORDER BY s.name",
        (widget_id,),
    )
    return [r["name"] for r in rows]


# --- writes --------------------------------------------------------------------


async def add(db: Database, screen_id: str, data: PlacementCreate) -> Placement | None:
    """Returns the new placement, or None if the screen doesn't exist."""
    async with db.transaction() as conn:
        if not await _touch_screen(conn, screen_id):
            return None
        [placement] = await insert(conn, screen_id, [data])
    return placement


async def update(
    db: Database, screen_id: str, placement_id: str, changes: PlacementUpdate
) -> Placement | None:
    """Apply only the fields set in `changes`, re-validating the whole placement
    (so the box must still fit the panel). Returns None if not found on this screen."""
    async with db.transaction() as conn:
        # Read-modify-write inside the transaction so concurrent edits can't interleave.
        async with conn.execute(
            "SELECT * FROM placements WHERE id = ? AND screen_id = ?", (placement_id, screen_id)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None

        merged = _row_to_placement(row).model_dump() | changes.model_dump(exclude_unset=True)
        updated = Placement.model_validate(merged)

        try:
            await conn.execute(
                "UPDATE placements SET widget_id = ?, x = ?, y = ?, w = ?, h = ?, z = ?, "
                "condition = ? WHERE id = ?",
                (*_values(updated), placement_id),
            )
        except sqlite3.IntegrityError as e:
            raise UnknownWidget(f"widget {updated.widget_id} doesn't exist") from e
        await _touch_screen(conn, screen_id)
    return updated


async def remove(db: Database, screen_id: str, placement_id: str) -> bool:
    async with db.transaction() as conn:
        cur = await conn.execute(
            "DELETE FROM placements WHERE id = ? AND screen_id = ?", (placement_id, screen_id)
        )
        if cur.rowcount == 0:
            return False
        await _touch_screen(conn, screen_id)
    return True


async def replace(
    db: Database, screen_id: str, placements: list[PlacementCreate]
) -> list[Placement] | None:
    """Swap a screen's whole layout in one transaction. Placements get new ids.
    Returns None if the screen doesn't exist."""
    async with db.transaction() as conn:
        if not await _touch_screen(conn, screen_id):
            return None
        await conn.execute("DELETE FROM placements WHERE screen_id = ?", (screen_id,))
        return await insert(conn, screen_id, placements)
