"""SQLite connections and migrations.

Two `aiosqlite` connections per process, relying on WAL mode:

- **Writer:** every write goes through `transaction()` (or `execute()`), which
  holds a lock so concurrent coroutines (API requests, the scheduler) can't
  interleave statements inside one transaction.
- **Reader:** `fetchone()` / `fetchall()` use a separate read-only connection
  and never wait for the lock. WAL gives each read the last *committed* data,
  so no request can see another coroutine's half-finished transaction.

Inside a transaction, `db.fetchone()` / `db.fetchall()` read through the writer
instead, so code sees its own uncommitted writes.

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


class NestedTransactionError(RuntimeError):
    """A task tried to open a transaction while already inside one."""


class Database:
    def __init__(self, writer: aiosqlite.Connection):
        self._writer = writer
        self._reader: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()
        # The task currently inside transaction(), used to detect re-entry.
        self._tx_task: asyncio.Task | None = None

    @classmethod
    async def open(cls, path: str | Path) -> "Database":
        """Open (creating if needed) the database file at `path` and apply
        migrations. Must be a real file: two connections can't share `:memory:`."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        writer = await aiosqlite.connect(path)
        db = cls(writer)
        try:
            writer.row_factory = aiosqlite.Row
            await writer.execute("PRAGMA foreign_keys = ON")
            await writer.execute("PRAGMA journal_mode = WAL")
            await writer.execute("PRAGMA busy_timeout = 5000")
            await db.migrate()

            reader = await aiosqlite.connect(path)
            db._reader = reader
            reader.row_factory = aiosqlite.Row
            await reader.execute("PRAGMA busy_timeout = 5000")
            await reader.execute("PRAGMA query_only = ON")
        except BaseException:
            await db.close()
            raise
        return db

    async def close(self) -> None:
        if self._reader is not None:
            await self._reader.close()
        await self._writer.close()

    # --- reads ---------------------------------------------------------------

    def _in_transaction(self) -> bool:
        return self._tx_task is not None and self._tx_task is asyncio.current_task()

    def _read_conn(self) -> aiosqlite.Connection:
        # Read your own uncommitted writes inside a transaction; otherwise use
        # the reader (absent only while migrating during open()).
        if self._in_transaction() or self._reader is None:
            return self._writer
        return self._reader

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        async with self._read_conn().execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        async with self._read_conn().execute(sql, tuple(params)) as cur:
            return list(await cur.fetchall())

    # --- writes --------------------------------------------------------------

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[aiosqlite.Connection, None]:
        """Run writes atomically: commits on success, rolls back on error.

        Keep the block to database work: the lock is held until it exits, so
        awaiting a slow tool call or HTTP request inside it stalls every write.
        """
        if self._in_transaction():
            raise NestedTransactionError(
                "already inside a transaction; use its `conn` instead of opening another"
            )
        async with self._write_lock:
            self._tx_task = asyncio.current_task()
            try:
                await self._writer.execute("BEGIN")
                try:
                    yield self._writer
                except BaseException:
                    await self._writer.rollback()
                    raise
                else:
                    await self._writer.commit()
            finally:
                self._tx_task = None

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
