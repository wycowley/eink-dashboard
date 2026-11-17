"""Agent threads, their turns, and the model items exchanged in them."""

from typing import Any

from app.models import Thread, ThreadCreate, ThreadItem, Turn, TurnStatus

from .database import Database, from_json, new_id, now, to_json


def _row_to_thread(row) -> Thread:
    return Thread(
        id=row["id"], title=row["title"], created_at=row["created_at"], updated_at=row["updated_at"]
    )


def _row_to_turn(row) -> Turn:
    return Turn(
        id=row["id"],
        thread_id=row["thread_id"],
        status=row["status"],
        error=row["error"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


async def create(db: Database, data: ThreadCreate) -> Thread:
    thread_id, ts = new_id(), now()
    await db.execute(
        "INSERT INTO threads (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (thread_id, data.title, ts, ts),
    )
    return await get(db, thread_id)


async def get(db: Database, thread_id: str) -> Thread | None:
    row = await db.fetchone("SELECT * FROM threads WHERE id = ?", (thread_id,))
    return _row_to_thread(row) if row else None


async def list_all(
    db: Database, *, since: str | None = None, limit: int | None = None, offset: int = 0
) -> list[Thread]:
    """Most recently active first. With `since`, only threads active since then that
    have a message (an untitled thread was never sent one)."""
    sql, params = "SELECT * FROM threads", []
    if since is not None:
        sql += " WHERE updated_at >= ? AND title != ''"
        params.append(since)
    sql += " ORDER BY updated_at DESC"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    rows = await db.fetchall(sql, tuple(params))
    return [_row_to_thread(r) for r in rows]


async def set_title(db: Database, thread_id: str, title: str) -> None:
    await db.execute("UPDATE threads SET title = ? WHERE id = ?", (title, thread_id))


async def delete(db: Database, thread_id: str) -> bool:
    """Cascades to its turns and items. Its LLM usage rows are kept."""
    return await db.execute("DELETE FROM threads WHERE id = ?", (thread_id,)) > 0


# --- turns ---------------------------------------------------------------------


async def start_turn(db: Database, thread_id: str) -> Turn:
    turn_id, ts = new_id(), now()
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO turns (id, thread_id, status, started_at) VALUES (?, ?, 'running', ?)",
            (turn_id, thread_id, ts),
        )
        await conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (ts, thread_id))
    return await get_turn(db, turn_id)


async def finish_turn(
    db: Database, turn_id: str, status: TurnStatus, *, error: str | None = None
) -> None:
    await db.execute(
        "UPDATE turns SET status = ?, error = ?, finished_at = ? WHERE id = ?",
        (status, error, now(), turn_id),
    )


async def fail_running_turns(db: Database, error: str) -> int:
    """For startup: turns still `running` were cut off by a restart."""
    return await db.execute(
        "UPDATE turns SET status = 'failed', error = ?, finished_at = ? WHERE status = 'running'",
        (error, now()),
    )


async def get_turn(db: Database, turn_id: str) -> Turn | None:
    row = await db.fetchone("SELECT * FROM turns WHERE id = ?", (turn_id,))
    return _row_to_turn(row) if row else None


async def list_turns(db: Database, thread_id: str) -> list[Turn]:
    rows = await db.fetchall(
        "SELECT * FROM turns WHERE thread_id = ? ORDER BY started_at, rowid", (thread_id,)
    )
    return [_row_to_turn(r) for r in rows]


# --- items ---------------------------------------------------------------------


async def add_items(
    db: Database, thread_id: str, turn_id: str, items: list[dict[str, Any]]
) -> None:
    ts = now()
    async with db.transaction() as conn:
        await conn.executemany(
            "INSERT INTO thread_items (thread_id, turn_id, item, created_at) VALUES (?, ?, ?, ?)",
            [(thread_id, turn_id, to_json(item), ts) for item in items],
        )
        await conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (ts, thread_id))


async def list_items(db: Database, thread_id: str) -> list[ThreadItem]:
    rows = await db.fetchall(
        "SELECT * FROM thread_items WHERE thread_id = ? ORDER BY id", (thread_id,)
    )
    return [
        ThreadItem(
            id=r["id"], turn_id=r["turn_id"], item=from_json(r["item"]), created_at=r["created_at"]
        )
        for r in rows
    ]
