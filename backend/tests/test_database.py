"""Connection-level behavior: read isolation, nesting, and startup cleanup."""

import asyncio

import pytest

from app.db import state
from app.db.database import Database, NestedTransactionError


async def test_other_tasks_never_see_uncommitted_writes(db):
    inserted = asyncio.Event()
    release = asyncio.Event()

    async def writer():
        async with db.transaction() as conn:
            await conn.execute(
                "INSERT INTO state (key, value, updated_at) VALUES ('k', '1', 'now')"
            )
            inserted.set()
            await release.wait()
            raise RuntimeError("roll back")

    task = asyncio.create_task(writer())
    await inserted.wait()
    # Mid-transaction, a read from another task neither blocks nor sees the row.
    assert await asyncio.wait_for(state.get(db, "k"), timeout=1) is None
    release.set()
    with pytest.raises(RuntimeError):
        await task
    assert await state.get(db, "k") is None


async def test_committed_writes_are_visible_to_readers(db):
    await state.set(db, "k", 1)
    assert (await state.get(db, "k")).value == 1


async def test_reads_inside_a_transaction_see_its_own_writes(db):
    async with db.transaction() as conn:
        await conn.execute("INSERT INTO state (key, value, updated_at) VALUES ('k', '1', 'now')")
        assert await db.fetchone("SELECT 1 FROM state WHERE key = 'k'") is not None


async def test_nested_transaction_raises_instead_of_hanging(db):
    async def nested():
        async with db.transaction():
            await state.set(db, "k", 1)  # a repo write opens its own transaction

    with pytest.raises(NestedTransactionError):
        await asyncio.wait_for(nested(), timeout=1)
    # The failed outer transaction released the lock; writes still work.
    await asyncio.wait_for(state.set(db, "k", 2), timeout=1)


async def test_concurrent_transactions_from_different_tasks_wait(db):
    await asyncio.gather(*(state.set(db, f"k{i}", i) for i in range(20)))
    assert len(await state.list_all(db)) == 20


async def test_reader_is_read_only(db):
    with pytest.raises(Exception, match="readonly"):
        await db.fetchone("INSERT INTO state (key, value, updated_at) VALUES ('k', '1', 'now')")


async def test_open_closes_connections_when_migration_fails(tmp_path, monkeypatch):
    async def boom(self):
        raise RuntimeError("bad migration")

    closed = []
    real_close = Database.close

    async def tracking_close(self):
        closed.append(True)
        await real_close(self)

    monkeypatch.setattr(Database, "migrate", boom)
    monkeypatch.setattr(Database, "close", tracking_close)
    with pytest.raises(RuntimeError, match="bad migration"):
        await Database.open(tmp_path / "x.db")
    assert closed == [True]
