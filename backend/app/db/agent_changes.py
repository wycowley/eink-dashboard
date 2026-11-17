"""The agent's change journal: what each turn created, changed or deleted."""

from typing import Any

from app.models import Change, ChangeEntity

from .database import Database, from_json, now, to_json


def _row_to_change(row) -> Change:
    return Change(
        id=row["id"],
        turn_id=row["turn_id"],
        seq=row["seq"],
        entity=row["entity"],
        entity_id=row["entity_id"],
        before=from_json(row["before"]),
        after=from_json(row["after"]),
        undone_at=row["undone_at"],
    )


async def add(
    db: Database,
    turn_id: str,
    entity: ChangeEntity,
    entity_id: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> Change:
    async with db.transaction() as conn:
        async with conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM agent_changes WHERE turn_id = ?", (turn_id,)
        ) as cur:
            [seq] = await cur.fetchone()
        cur = await conn.execute(
            "INSERT INTO agent_changes (turn_id, seq, entity, entity_id, before, after) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                turn_id,
                seq,
                entity,
                entity_id,
                None if before is None else to_json(before),
                None if after is None else to_json(after),
            ),
        )
        change_id = cur.lastrowid
    return await get(db, change_id)


async def get(db: Database, change_id: int) -> Change | None:
    row = await db.fetchone("SELECT * FROM agent_changes WHERE id = ?", (change_id,))
    return _row_to_change(row) if row else None


async def list_for_turn(
    db: Database, turn_id: str, *, include_undone: bool = True
) -> list[Change]:
    """In the order they were made."""
    sql = "SELECT * FROM agent_changes WHERE turn_id = ?"
    if not include_undone:
        sql += " AND undone_at IS NULL"
    rows = await db.fetchall(sql + " ORDER BY seq", (turn_id,))
    return [_row_to_change(r) for r in rows]


async def mark_undone(db: Database, change_id: int) -> None:
    await db.execute("UPDATE agent_changes SET undone_at = ? WHERE id = ?", (now(), change_id))


async def live_counts(db: Database, thread_id: str) -> dict[str, int]:
    """Changes not yet undone, by turn id."""
    rows = await db.fetchall(
        "SELECT c.turn_id, COUNT(*) AS n FROM agent_changes c JOIN turns t ON t.id = c.turn_id"
        " WHERE t.thread_id = ? AND c.undone_at IS NULL GROUP BY c.turn_id",
        (thread_id,),
    )
    return {r["turn_id"]: r["n"] for r in rows}
