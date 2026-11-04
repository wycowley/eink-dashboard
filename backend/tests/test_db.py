import pytest
from pydantic import ValidationError

from app.db import automations, connections, secrets, state, tools
from app.db.database import Database, _migrations
from app.models import (
    AutomationCreate,
    AutomationStep,
    ConnectionCreate,
    IntervalSchedule,
    ToolCreate,
)


async def test_migrations_apply_and_are_idempotent(tmp_path):
    path = tmp_path / "x.db"
    db = await Database.open(path)
    latest = _migrations()[-1][0]
    assert await db.schema_version() == latest
    await db.close()
    db = await Database.open(path)  # re-open: nothing re-applied
    assert await db.schema_version() == latest
    await db.close()


async def test_tool_crud(db):
    data = ToolCreate(
        name="todoist_tasks",
        description="List open Todoist tasks",
        kind="http",
        secrets=["api_key"],
        config={"url": "https://api.todoist.com/rest/v2/tasks"},
    )
    tool = await tools.create(db, data)
    assert tool.config["url"].startswith("https://")
    assert (await tools.get_by_name(db, "todoist_tasks")).id == tool.id

    updated = await tools.update(db, tool.id, data.model_copy(update={"description": "x"}))
    assert updated.description == "x"
    assert [t.name for t in await tools.list_all(db)] == ["todoist_tasks"]
    assert await tools.delete(db, tool.id)
    assert await tools.get(db, tool.id) is None


def test_tool_config_validated_per_kind():
    with pytest.raises(ValidationError):
        ToolCreate(name="bad", description="", kind="http", config={"method": "GET"})


async def test_automation_crud_and_run_record(db):
    auto = await automations.create(
        db,
        AutomationCreate(
            name="weather",
            schedule=IntervalSchedule(every_seconds=1800),
            steps=[AutomationStep(tool="weather", inputs={"lat": 1}, output_key="weather.today")],
        ),
    )
    assert auto.schedule.every_seconds == 1800
    assert auto.status == "active" and auto.last_run_at is None

    await automations.record_run(db, auto.id, "error", error="boom")
    await automations.set_status(db, auto.id, "blocked")
    got = await automations.get(db, auto.id)
    assert (got.last_run_status, got.last_error, got.status) == ("error", "boom", "blocked")
    assert got.last_run_at is not None


async def test_state_upsert_stale_and_prefix(db):
    await state.set(db, "weather.today", {"high": 70}, source="automation:a")
    await state.set(db, "weatherXtoday", 1)
    await state.mark_stale(db, source="automation:a")
    assert (await state.get(db, "weather.today")).stale

    entry = await state.set(db, "weather.today", {"high": 72}, source="automation:a")
    assert entry.value == {"high": 72} and not entry.stale

    assert [e.key for e in await state.list_all(db, prefix="weather.")] == ["weather.today"]
    assert await state.snapshot(db) == {"weather.today": {"high": 72}, "weatherXtoday": 1}


async def test_connection_secrets_and_cascade(db):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="todoist", display_name="Todoist")
    )
    await secrets.set(db, conn.id, "api_key", "abc")
    await secrets.set(db, conn.id, "api_key", "def")
    assert await secrets.get_for_connection(db, conn.id) == {"api_key": "def"}

    got = await connections.get(db, conn.id)
    assert got.secret_names == ["api_key"]
    assert "def" not in got.model_dump_json()  # secret values never on the model

    await secrets.set_many(db, conn.id, {"token": "t"})
    assert await secrets.get_for_connection(db, conn.id) == {"token": "t"}

    await connections.set_status(db, conn.id, "needs_reauth", error="invalid_grant")
    got = await connections.get(db, conn.id)
    assert got.status == "needs_reauth" and got.last_ok_at is None
    await connections.set_status(db, conn.id, "connected")
    assert (await connections.get(db, conn.id)).last_ok_at is not None

    await connections.delete(db, conn.id)
    assert await secrets.get_for_connection(db, conn.id) == {}


async def test_transaction_rolls_back(db):
    with pytest.raises(RuntimeError):
        async with db.transaction() as conn:
            await conn.execute(
                "INSERT INTO state (key, value, updated_at) VALUES ('k', '1', 'now')"
            )
            raise RuntimeError
    assert await state.get(db, "k") is None
