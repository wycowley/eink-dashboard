"""The only module that reads secret values.

Callers (the automation executor, the "test this tool" endpoint, auth/) load a
connection's secrets here and pass them into a tool's `run()`. Never return
these values from the API, write them to state, or put them in LLM prompts.

Values are stored as plaintext for now: the DB lives on the user's own Pi.
Encrypting at rest can be added here without changing callers.
"""

from .database import Database, now


async def set(db: Database, connection_id: str, name: str, value: str) -> None:
    await db.execute(
        "INSERT INTO secrets (connection_id, name, value, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(connection_id, name) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        (connection_id, name, value, now()),
    )


async def set_many(db: Database, connection_id: str, values: dict[str, str]) -> None:
    """Replace a connection's secrets in one transaction (used on reconnect)."""
    ts = now()
    async with db.transaction() as conn:
        await conn.execute("DELETE FROM secrets WHERE connection_id = ?", (connection_id,))
        await conn.executemany(
            "INSERT INTO secrets (connection_id, name, value, updated_at) VALUES (?, ?, ?, ?)",
            [(connection_id, k, v, ts) for k, v in values.items()],
        )


async def get_for_connection(db: Database, connection_id: str) -> dict[str, str]:
    rows = await db.fetchall(
        "SELECT name, value FROM secrets WHERE connection_id = ?", (connection_id,)
    )
    return {r["name"]: r["value"] for r in rows}


async def delete(db: Database, connection_id: str, name: str) -> bool:
    return (
        await db.execute(
            "DELETE FROM secrets WHERE connection_id = ? AND name = ?", (connection_id, name)
        )
        > 0
    )
