"""SQLite connection and migrations.

One shared `aiosqlite` connection per process. Reads go straight through;
writes use `transaction()`, which holds a lock so concurrent coroutines (API
requests, the scheduler) can't interleave statements inside one transaction.

Migrations are numbered `.sql` files in `migrations/`, applied in order and
tracked with `PRAGMA user_version`. To change the schema, add the next file
(e.g. `0002_add_runs.sql`); never edit one that has shipped.
"""

import asyncio
import json
import re
import uuid
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_MIGRATION_NAME = re.compile(r"^(\d+)_.+\.sql$")


class Database:
    def __init__(self, conn: aiosqlite.Connection):
        self._conn = conn
        self._write_lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: str | Path) -> "Database":
        """Open (creating if needed) the database at `path` and apply migrations.
        Pass ":memory:" for tests."""
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute("PRAGMA busy_timeout = 5000")
        db = cls(conn)
        await db.migrate()
        return db

    async def close(self) -> None:
        await self._conn.close()

    # --- queries -------------------------------------------------------------

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        async with self._conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        async with self._conn.execute(sql, tuple(params)) as cur:
            return list(await cur.fetchall())

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[aiosqlite.Connection, None]:
        """Run writes atomically: commits on success, rolls back on error."""
        async with self._write_lock:
            await self._conn.execute("BEGIN")
            try:
                yield self._conn
            except BaseException:
                await self._conn.rollback()
                raise
            else:
                await self._conn.commit()

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run a single write in its own transaction. Returns the affected row count."""
        async with self.transaction() as conn:
            cur = await conn.execute(sql, tuple(params))
            return cur.rowcount

    # --- migrations ----------------------------------------------------------

    async def schema_version(self) -> int:
        row = await self.fetchone("PRAGMA user_version")
        return row[0]

    async def migrate(self) -> None:
        current = await self.schema_version()
        for version, path in _migrations():
            if version <= current:
                continue
            async with self.transaction() as conn:
                # executescript() would commit implicitly, so run statements one by one.
                for statement in _split_sql(path.read_text()):
                    await conn.execute(statement)
                await conn.execute(f"PRAGMA user_version = {version}")


def _migrations() -> list[tuple[int, Path]]:
    found = []
    for path in MIGRATIONS_DIR.glob("*.sql"):
        match = _MIGRATION_NAME.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort()
    versions = [v for v, _ in found]
    if len(versions) != len(set(versions)):
        raise RuntimeError(f"duplicate migration numbers in {MIGRATIONS_DIR}")
    return found


def _split_sql(script: str) -> list[str]:
    # Naive split on ";": fine for plain DDL. Don't put ";" inside string
    # literals or triggers in migration files.
    lines = [line for line in script.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


# --- helpers shared by the repo modules ---------------------------------------


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> str:
    return datetime.now(UTC).isoformat()


def to_json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def from_json(text: str | None) -> Any:
    return None if text is None else json.loads(text)
