import pytest
from pydantic import ValidationError

from app.db import automations, connections, namespaces, secrets, state, tools
from app.db.database import Database, _migrations, _split_sql
from app.db.namespaces import NamespaceInUse
from app.models import (
    AutomationCreate,
    ConnectionCreate,
    IntervalSchedule,
    NamespaceCreate,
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


async def _namespace(db, name="todoist"):
    return await namespaces.create(
        db, NamespaceCreate(name=name, description=f"Manage {name} tasks and projects.")
    )


async def test_tool_crud(db):
    ns = await _namespace(db)
    data = ToolCreate(
        name="todoist_tasks",
        description="List open Todoist tasks",
        kind="code",
        namespace_id=ns.id,
        secrets=["todoist_api_key"],
        config={"source": "async def run(inputs, ctx):\n    return 1", "hosts": ["api.todoist.com"]},
    )
    tool = await tools.create(db, data)
    assert tool.config["hosts"] == ["api.todoist.com"]
    assert (await tools.get_by_name(db, "todoist_tasks")).id == tool.id

    updated = await tools.update(db, tool.id, data.model_copy(update={"description": "x"}))
    assert updated.description == "x"
    # Plus the seeded builtins.
    assert [t.name for t in await tools.list_all(db)] == ["gmail_messages", "llm_transform", "panel_image", "rss_items", "todoist_tasks", "weather"]
    assert await tools.delete(db, tool.id)
    assert await tools.get(db, tool.id) is None


def test_tool_config_validated_per_kind():
    with pytest.raises(ValidationError):
        ToolCreate(
            name="bad", description="", kind="code", namespace_id="n", config={"hosts": []}
        )


async def test_namespace_crud_and_tool_grouping(db):
    todoist, weather = await _namespace(db, "todoist"), await _namespace(db, "open_meteo")
    assert (await namespaces.get_by_name(db, "open_meteo")).id == weather.id
    assert [n.name for n in await namespaces.list_all(db)] == [
        "gmail", "images", "llm", "open_meteo", "rss", "todoist", "weather"
    ]

    tool = await tools.create(
        db,
        ToolCreate(
            name="forecast",
            description="Daily forecast for a location",
            kind="code",
            namespace_id=weather.id,
            config={"source": "async def run(inputs, ctx):\n    return 1"},
        ),
    )
    assert [t.name for t in await tools.list_by_namespace(db, weather.id)] == ["forecast"]
    assert await tools.list_by_namespace(db, todoist.id) == []

    updated = await namespaces.update(
        db, weather.id, NamespaceCreate(name="weather_api", description="Weather data.")
    )
    assert updated.name == "weather_api"

    with pytest.raises(NamespaceInUse) as exc:
        await namespaces.delete(db, weather.id)
    assert exc.value.tool_names == ["forecast"]

    await tools.delete(db, tool.id)
    assert await namespaces.delete(db, weather.id)


async def test_tool_requires_existing_namespace(db):
    with pytest.raises(Exception, match="FOREIGN KEY"):
        await tools.create(
            db,
            ToolCreate(
                name="orphan",
                description="x",
                kind="code",
                namespace_id="missing",
                config={"source": "async def run(inputs, ctx):\n    return 1"},
            ),
        )


def test_namespace_validation():
    with pytest.raises(ValidationError):
        NamespaceCreate(name="Bad Name", description="x")
    with pytest.raises(ValidationError):
        NamespaceCreate(name="ok", description="")


async def test_namespace_migration_parks_existing_tools(tmp_path):
    db = await Database.open(tmp_path / "x.db")
    # Roll back to schema 1 with a tool already in it, then re-migrate.
    async with db.transaction() as conn:
        await conn.execute("DROP TABLE tools")
        await conn.execute("DROP TABLE namespaces")
        for table in (
            "agent_changes",
            "thread_items",
            "turns",
            "threads",
            "llm_calls",
            "approvals",
            "settings",
            "automation_runs",
        ):
            await conn.execute(f"DROP TABLE {table}")
        await conn.execute("ALTER TABLE state DROP COLUMN origins")
        schema_1 =_migrations()[0][1].read_text()
        await conn.execute("DROP TABLE secrets")
        await conn.execute("DROP TABLE connections")
        for table in ("connections", "secrets"):
            await conn.execute(
                next(s for s in _split_sql(schema_1) if s.startswith(f"CREATE TABLE {table}"))
            )
        tools_ddl = next(s for s in _split_sql(schema_1) if s.startswith("CREATE TABLE tools"))
        await conn.execute(tools_ddl)
        await conn.execute(
            "INSERT INTO tools (id, name, description, kind, input_schema, output_schema, "
            "config, created_at, updated_at) VALUES ('t1', 'old', 'd', 'http', '{}', '{}', "
            "'{\"url\": \"https://x\"}', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00')"
        )
        await conn.execute("DROP TABLE automations")
        await conn.execute(
            next(s for s in _split_sql(schema_1) if s.startswith("CREATE TABLE automations"))
        )
        await conn.execute(
            "INSERT INTO automations (id, name, schedule, steps, created_at, updated_at) VALUES "
            "('a1', 'old', '{\"kind\":\"manual\"}', "
            "'[{\"tool\":\"weather\",\"inputs\":{\"location\":\"Provo\"},\"output_key\":\"w\"}]', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        )
        await conn.execute("PRAGMA user_version = 1")
    await db.migrate()

    # Old http tools are gone; their namespace was still made.
    assert await tools.get(db, "t1") is None
    assert (await namespaces.get(db, "uncategorized")).name == "uncategorized"
    auto = await automations.get(db, "a1")
    assert (auto.tool, auto.inputs, auto.output_key) == ("weather", {"location": "Provo"}, "w")
    await db.close()


async def test_namespace_migration_skips_placeholder_when_no_tools(db):
    # Only the seeded builtin namespaces, no placeholder.
    assert [n.name for n in await namespaces.list_all(db)] == ["gmail", "images", "llm", "rss", "weather"]


async def test_automation_crud_and_run_record(db):
    auto = await automations.create(
        db,
        AutomationCreate(
            name="weather",
            schedule=IntervalSchedule(every_seconds=1800),
            tool="weather",
            inputs={"lat": 1},
            output_key="weather.today",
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


async def test_state_write_reports_changes(db):
    assert await state.write(db, "k", {"a": 1, "b": [1, 2]}, source="automation:a")
    first = await state.get(db, "k")

    assert not await state.write(db, "k", {"b": [1, 2], "a": 1}, source="automation:a")
    assert (await state.get(db, "k")).updated_at == first.updated_at

    await state.mark_stale(db, source="automation:a")
    assert not await state.write(db, "k", {"a": 1, "b": [1, 2]}, source="automation:a")
    assert not (await state.get(db, "k")).stale

    assert await state.write(db, "n", 1)
    assert await state.write(db, "n", True)
    assert await state.write(db, "k", {"a": 2, "b": [1, 2]})


async def test_connection_secrets_and_cascade(db):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="todoist", display_name="Todoist")
    )
    await secrets.set(db, conn.id, "todoist_api_key", "abc")
    await secrets.set(db, conn.id, "todoist_api_key", "def")
    assert await secrets.get_for_connection(db, conn.id) == {"todoist_api_key": "def"}

    got = await connections.get(db, conn.id)
    assert got.secret_names == ["todoist_api_key"]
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
