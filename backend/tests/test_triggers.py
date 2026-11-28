"""on_change automations."""

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.db import automations, state
from app.db.database import Database, now
from app.main import create_app
from app.models import Automation, AutomationCreate
from app.runtime.executor import ToolError, resolve_inputs
from app.runtime.scheduler import Runner
from app.runtime.triggers import find_cycle
from app.tools import base


class Recorder:
    """Fake builtin: returns `inputs["value"]`, records calls."""

    def __init__(self, name: str):
        self.name = name
        self.calls: list[dict[str, Any]] = []

    async def run(self, inputs: dict[str, Any], secrets: dict[str, str]) -> Any:
        self.calls.append(inputs)
        return inputs.get("value")


async def _add_tool_row(db: Database, name: str) -> None:
    ts = now()
    await db.execute(
        "INSERT INTO tools (id, name, description, kind, namespace_id, input_schema, "
        "output_schema, secrets, connection_id, config, created_at, updated_at) "
        "VALUES (?, ?, '', 'builtin', 'weather', '{}', '{}', '[]', NULL, '{}', ?, ?)",
        (name, name, ts, ts),
    )


@pytest.fixture
def fakes(monkeypatch):
    tools = {name: Recorder(name) for name in ("fetch", "summarize")}
    for t in tools.values():
        monkeypatch.setitem(base._registry, t.name, t)
    return tools


@pytest.fixture
async def chain_db(db, fakes):
    for name in fakes:
        await _add_tool_row(db, name)
    return db


def _auto(name, schedule, tool, inputs, output_key, **kw) -> AutomationCreate:
    return AutomationCreate(
        name=name, schedule=schedule, tool=tool, inputs=inputs, output_key=output_key, **kw
    )


FETCH = _auto("fetch", {"kind": "manual"}, "fetch", {"value": ["a", "b"]}, "email.latest")
SUMMARIZE = _auto(
    "summarize",
    {"kind": "on_change", "keys": ["email.latest"]},
    "summarize",
    {"value": {"emails": {"$state": "email.latest"}, "style": "short"}},
    "email.summary",
)


async def test_resolve_inputs_nested(db):
    await state.set(db, "a", [1, 2])
    resolved = await resolve_inputs(db, {"x": {"$state": "a"}, "y": [{"$state": "a"}, 3], "z": 1})
    assert resolved == {"x": [1, 2], "y": [[1, 2], 3], "z": 1}
    assert await resolve_inputs(db, {"$state": "a", "b": 1}) == {"$state": "a", "b": 1}
    with pytest.raises(ToolError, match="isn't set yet"):
        await resolve_inputs(db, {"x": {"$state": "missing"}})


async def test_resolve_now(db):
    at = datetime(2026, 11, 27, 9, 30, 15, 123, tzinfo=timezone(timedelta(hours=-7)))  # a Friday
    inputs = {
        "now": {"$now": {}},
        "week": {"$now": {"offset": "7d"}},
        "nested": [{"$now": {"offset": "-2h", "start_of": "hour"}}],
        "monday": {"$now": {"start_of": "week", "format": "date"}},
        "month": {"$now": {"offset": "1w", "start_of": "month", "format": "date"}},
        "unix": {"$now": {"offset": "30m", "format": "unix"}},
    }
    resolved = await resolve_inputs(db, inputs, at=at)
    local = at.astimezone()
    assert resolved["now"] == local.replace(microsecond=0).isoformat()
    assert resolved["week"] == (local + timedelta(days=7)).replace(microsecond=0).isoformat()
    two_ago = (local - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    assert resolved["nested"] == [two_ago.isoformat()]
    assert resolved["monday"] == (local - timedelta(days=local.weekday())).date().isoformat()
    assert resolved["month"] == (local + timedelta(weeks=1)).date().replace(day=1).isoformat()
    assert resolved["unix"] == int(at.timestamp()) + 1800
    assert await resolve_inputs(db, {"$now": {}, "b": 1}) == {"$now": {}, "b": 1}


@pytest.mark.parametrize(
    "spec",
    [{"offset": "7 days"}, {"start_of": "year"}, {"format": "rfc"}, {"extra": 1}, "7d"],
)
def test_bad_now_rejected(spec):
    with pytest.raises(ValidationError, match="now"):
        AutomationCreate(
            name="x", schedule={"kind": "manual"}, tool="t",
            inputs={"a": [{"$now": spec}]}, output_key="k",
        )


async def test_change_triggers_downstream_and_same_value_does_not(chain_db, fakes):
    fetch = await automations.create(chain_db, FETCH)
    await automations.create(chain_db, SUMMARIZE)
    runner = Runner(chain_db)

    result = await runner.run(fetch)
    assert result.status == "ok" and result.changed
    await runner.drain()
    assert fakes["summarize"].calls == [{"value": {"emails": ["a", "b"], "style": "short"}}]
    assert (await state.get(chain_db, "email.summary")).value == {
        "emails": ["a", "b"], "style": "short"
    }

    result = await runner.run(fetch)
    assert result.status == "ok" and not result.changed
    await runner.drain()
    assert len(fakes["summarize"].calls) == 1

    fetch = await automations.update(
        chain_db, fetch.id, FETCH.model_copy(update={"inputs": {"value": ["c"]}})
    )
    await runner.run(fetch)
    await runner.drain()
    assert len(fakes["summarize"].calls) == 2


async def test_failed_upstream_triggers_nothing(chain_db, fakes):
    broken = await automations.create(chain_db, FETCH.model_copy(update={"tool": "nope"}))
    await automations.create(chain_db, SUMMARIZE)
    runner = Runner(chain_db)
    assert (await runner.run(broken)).status == "error"
    await runner.drain()
    assert fakes["summarize"].calls == []


async def test_disabled_downstream_is_skipped(chain_db, fakes):
    fetch = await automations.create(chain_db, FETCH)
    await automations.create(chain_db, SUMMARIZE.model_copy(update={"enabled": False}))
    runner = Runner(chain_db)
    await runner.run(fetch)
    await runner.drain()
    assert fakes["summarize"].calls == []


async def test_repeated_triggers_coalesce(chain_db, fakes):
    summarize = await automations.create(chain_db, SUMMARIZE)
    await state.set(chain_db, "email.latest", ["a"])
    runner = Runner(chain_db)
    for _ in range(5):
        runner.trigger(summarize.id)
    await runner.drain()
    assert len(fakes["summarize"].calls) == 1


def _stored(name, schedule, output_key) -> Automation:
    return Automation(
        id=f"id-{name}", name=name, schedule=schedule, tool="t", output_key=output_key,
        created_at=now(), updated_at=now(),
    )


def test_find_cycle():
    a = _stored("a", {"kind": "manual"}, "x")
    b = _stored("b", {"kind": "on_change", "keys": ["x"]}, "y")
    assert find_cycle(_auto("c", {"kind": "on_change", "keys": ["y"]}, "t", {}, "z"), [a, b]) is None

    loop = _auto("c", {"kind": "on_change", "keys": ["y"]}, "t", {}, "x")
    assert find_cycle(loop, [a, b]) == ["c", "b", "c"]

    b2 = _auto("b", {"kind": "manual"}, "t", {}, "y")
    c = _stored("c", {"kind": "on_change", "keys": ["y"]}, "x")
    assert find_cycle(b2, [a, b, c], replacing=b.id) is None
    assert find_cycle(b, [a, b, c], replacing=b.id) == ["b", "c", "b"]


def test_self_trigger_is_invalid():
    with pytest.raises(ValueError, match="its own output"):
        _auto("a", {"kind": "on_change", "keys": ["x"]}, "t", {}, "x")


def test_api_chain_loops_and_manual_state_writes(tmp_path, fakes):
    import time

    settings = Settings(data_dir=tmp_path, scheduler_enabled=False)
    with TestClient(create_app(settings)) as client:
        portal_db = client.app.state.db
        for name in fakes:
            client.portal.call(_add_tool_row, portal_db, name)

        fetch = client.post("/api/automations", json=FETCH.model_dump()).json()
        summarize = client.post("/api/automations", json=SUMMARIZE.model_dump())
        assert summarize.status_code == 201

        loop = _auto("loop", {"kind": "on_change", "keys": ["email.summary"]}, "fetch", {}, "email.latest")
        resp = client.post("/api/automations", json=loop.model_dump())
        assert resp.status_code == 422
        assert "loop → summarize → loop" in resp.json()["detail"]

        def wait_for_summary(count):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and len(fakes["summarize"].calls) < count:
                time.sleep(0.02)
            return len(fakes["summarize"].calls)

        assert client.post(f"/api/automations/{fetch['id']}/run").json()["last_run_status"] == "ok"
        assert wait_for_summary(1) == 1

        client.put("/api/state/email.latest", json={"value": ["by hand"]})
        assert wait_for_summary(2) == 2
        client.put("/api/state/email.latest", json={"value": ["by hand"]})
        time.sleep(0.1)
        assert len(fakes["summarize"].calls) == 2

        second = SUMMARIZE.model_copy(update={"name": "summarize 2", "output_key": "email.summary2"})
        client.post("/api/automations", json=second.model_dump())
        assert wait_for_summary(3) == 3
