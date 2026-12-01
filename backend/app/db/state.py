"""Dashboard state: a JSON value per key. Keys are dotted by convention
(e.g. "weather.today", "system.connections")."""

import json
from typing import Any

from app.models import StateEntry

from .database import Database, from_json, now, to_json


def _row_to_entry(row) -> StateEntry:
    return StateEntry(
        key=row["key"],
        value=from_json(row["value"]),
        source=row["source"],
        stale=bool(row["stale"]),
        updated_at=row["updated_at"],
    )


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


async def write(
    db: Database,
    key: str,
    value: Any,
    *,
    source: str | None = None,
    origins: dict[str, list[dict[str, Any]]] | None = None,
) -> bool:
    """Write and clear the stale flag. Returns whether the value changed;
    `updated_at` only moves when it did. `origins`: what it was made from."""
    made_from = None if origins is None else to_json(origins)
    async with db.transaction() as conn:
        row = await db.fetchone("SELECT value FROM state WHERE key = ?", (key,))
        if row is not None and _canonical(from_json(row["value"])) == _canonical(value):
            await conn.execute(
                "UPDATE state SET stale = 0, source = ?, origins = ? WHERE key = ?",
                (source, made_from, key),
            )
            return False
        await conn.execute(
            "INSERT INTO state (key, value, source, origins, stale, updated_at) "
            "VALUES (?, ?, ?, ?, 0, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, source = excluded.source, "
            "origins = excluded.origins, stale = 0, updated_at = excluded.updated_at",
            (key, to_json(value), source, made_from, now()),
        )
        return True


async def set(db: Database, key: str, value: Any, *, source: str | None = None) -> StateEntry:
    await write(db, key, value, source=source)
    return await get(db, key)


async def get(db: Database, key: str) -> StateEntry | None:
    row = await db.fetchone("SELECT * FROM state WHERE key = ?", (key,))
    return _row_to_entry(row) if row else None


async def get_origins(db: Database, key: str) -> dict[str, list[dict[str, Any]]] | None:
    """None: not recorded."""
    row = await db.fetchone("SELECT origins FROM state WHERE key = ?", (key,))
    return from_json(row["origins"]) if row and row["origins"] else None


async def list_all(db: Database, *, prefix: str | None = None) -> list[StateEntry]:
    if prefix:
        # Escape LIKE wildcards so "a_b" doesn't match "axb".
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = await db.fetchall(
            "SELECT * FROM state WHERE key LIKE ? ESCAPE '\\' ORDER BY key", (escaped + "%",)
        )
    else:
        rows = await db.fetchall("SELECT * FROM state ORDER BY key")
    return [_row_to_entry(r) for r in rows]


async def snapshot(db: Database) -> dict[str, Any]:
    """All state as {key: value}: what a screen template is rendered against."""
    return {e.key: e.value for e in await list_all(db)}


async def mark_stale(db: Database, *, source: str) -> int:
    """Flag every value written by `source` as stale (its producer is failing)."""
    return await db.execute("UPDATE state SET stale = 1 WHERE source = ?", (source,))


async def delete(db: Database, key: str) -> bool:
    return await db.execute("DELETE FROM state WHERE key = ?", (key,)) > 0
