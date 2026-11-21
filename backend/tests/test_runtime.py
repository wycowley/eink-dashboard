from datetime import UTC, datetime, timedelta

import httpx2
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import automations, connections, secrets, state, tools
from app.main import create_app
from app.models import AutomationCreate, ConnectionCreate
from app.runtime.executor import run_automation
from app.runtime.scheduler import Runner, is_due

FAKE_RESPONSE = {
    "name": "London",
    "main": {"temp": 15.2, "feels_like": 14.8, "humidity": 70},
    "weather": [{"main": "Clouds", "description": "overcast clouds"}],
    "wind": {"speed": 3.1},
}


def _fake_openweather(monkeypatch, status=200, body=FAKE_RESPONSE):
    calls = []

    async def fake_get(self, url, params=None, **kwargs):
        calls.append(params)
        # Like httpx2, include the URL (and api key) in the error.
        return httpx2.Response(status, json=body, request=httpx2.Request("GET", url, params=params))

    monkeypatch.setattr(httpx2.AsyncClient, "get", fake_get)
    return calls


async def _link_weather_key(db, key="sekrit-key"):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openweathermap", display_name="OWM")
    )
    await secrets.set(db, conn.id, "weather_api_key", key)
    await tools.set_connection(db, "weather", conn.id)
    return conn


def _weather_automation(**overrides):
    fields = {
        "name": "weather",
        "schedule": {"kind": "interval", "every_seconds": 600},
        "tool": "weather",
        "inputs": {"location": "London,GB"},
        "output_key": "weather.now",
    }
    return AutomationCreate(**(fields | overrides))


async def test_run_writes_state_and_records_ok(db, monkeypatch):
    calls = _fake_openweather(monkeypatch)
    await _link_weather_key(db)
    a = await automations.create(db, _weather_automation())

    assert (await run_automation(db, a)).status == "ok"

    assert calls[0]["appid"] == "sekrit-key"
    entry = await state.get(db, "weather.now")
    assert entry.value["temperature"] == 15.2
    assert entry.source == f"automation:{a.id}" and not entry.stale
    after = await automations.get(db, a.id)
    assert after.last_run_status == "ok" and after.last_error is None and after.last_run_at


async def test_missing_connection_is_a_recorded_error(db):
    a = await automations.create(db, _weather_automation())
    assert (await run_automation(db, a)).status == "error"
    after = await automations.get(db, a.id)
    assert "has no connection" in after.last_error


async def test_failure_marks_state_stale_and_scrubs_secret(db, monkeypatch):
    _fake_openweather(monkeypatch)
    await _link_weather_key(db)
    a = await automations.create(db, _weather_automation())
    assert (await run_automation(db, a)).status == "ok"

    _fake_openweather(monkeypatch, status=401, body={"message": "Invalid API key"})
    assert (await run_automation(db, a)).status == "error"

    after = await automations.get(db, a.id)
    assert "401" in after.last_error
    assert "sekrit-key" not in after.last_error
    entry = await state.get(db, "weather.now")
    assert entry.stale and entry.value["temperature"] == 15.2  # last-good value kept


async def test_timeout(db, monkeypatch):
    import asyncio

    async def slow_get(self, url, params=None, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(httpx2.AsyncClient, "get", slow_get)
    await _link_weather_key(db)
    a = await automations.create(db, _weather_automation())
    assert (await run_automation(db, a, timeout=0.05)).status == "timeout"


async def test_is_due(db):
    a = await automations.create(db, _weather_automation())
    now = datetime.now(UTC)
    assert is_due(a, now)  # never run

    ran = a.model_copy(update={"last_run_at": now - timedelta(seconds=599)})
    assert not is_due(ran, now)
    assert is_due(ran, now + timedelta(seconds=1))

    assert not is_due(a.model_copy(update={"enabled": False}), now)
    assert not is_due(a.model_copy(update={"status": "blocked"}), now)
    manual = await automations.create(db, _weather_automation(schedule={"kind": "manual"}))
    assert not is_due(manual, now)


async def test_tick_runs_due_only_and_survives_failures(db, monkeypatch):
    calls = _fake_openweather(monkeypatch)
    await _link_weather_key(db)
    good = await automations.create(db, _weather_automation())
    broken = await automations.create(
        db, _weather_automation(name="broken", tool="nope", output_key="x")
    )
    runner = Runner(db)

    t0 = datetime.now(UTC)
    assert set(await runner.tick(t0)) == {good.id, broken.id}
    assert len(calls) == 1
    assert (await automations.get(db, broken.id)).last_run_status == "error"

    # Nothing is due again until the interval passes.
    assert await runner.tick(t0 + timedelta(seconds=60)) == []
    assert set(await runner.tick(t0 + timedelta(seconds=601))) == {good.id, broken.id}
    assert len(calls) == 2


def test_api_link_connection_test_tool_and_run(tmp_path, monkeypatch):
    _fake_openweather(monkeypatch)
    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as client:
        conn = client.post(
            "/api/connections",
            json={"type": "api_key", "provider": "openweathermap", "display_name": "OWM"},
        ).json()
        client.put(f"/api/connections/{conn['id']}/secrets/weather_api_key", json={"value": "k"})

        # Not linked yet: a clear 422.
        resp = client.post("/api/tools/weather/test", json={"inputs": {"location": "London"}})
        assert resp.status_code == 422 and "no connection" in resp.json()["detail"]

        linked = client.put("/api/tools/weather/connection", json={"connection_id": conn["id"]})
        assert linked.status_code == 200 and linked.json()["connection_id"] == conn["id"]
        assert client.put("/api/tools/weather/connection", json={"connection_id": "nope"}).status_code == 422

        resp = client.post("/api/tools/weather/test", json={"inputs": {"location": "London"}})
        assert resp.status_code == 200 and resp.json()["location_name"] == "London"

        # $state references are resolved for tests too.
        client.put("/api/state/home.city", json={"value": "London"})
        resp = client.post("/api/tools/weather/test", json={"inputs": {"location": {"$state": "home.city"}}})
        assert resp.status_code == 200
        resp = client.post("/api/tools/weather/test", json={"inputs": {"location": {"$state": "nope"}}})
        assert resp.status_code == 422 and "isn't set yet" in resp.json()["detail"]

        a = client.post(
            "/api/automations",
            json={
                "name": "weather",
                "schedule": {"kind": "manual"},
                "tool": "weather",
                "inputs": {"location": "London"},
                "output_key": "weather.now",
            },
        ).json()
        ran = client.post(f"/api/automations/{a['id']}/run").json()
        assert ran["last_run_status"] == "ok"
        assert client.get("/api/state/weather.now").json()["value"]["humidity"] == 70


def test_scheduler_runs_in_the_app(tmp_path, monkeypatch):
    """The lifespan's background loop really picks up a due automation."""
    import time

    _fake_openweather(monkeypatch)
    settings = Settings(data_dir=tmp_path, scheduler_tick_seconds=0.05)
    with TestClient(create_app(settings)) as client:
        conn = client.post(
            "/api/connections",
            json={"type": "api_key", "provider": "openweathermap", "display_name": "OWM"},
        ).json()
        client.put(f"/api/connections/{conn['id']}/secrets/weather_api_key", json={"value": "k"})
        client.put("/api/tools/weather/connection", json={"connection_id": conn["id"]})
        client.post(
            "/api/automations",
            json={
                "name": "weather",
                "schedule": {"kind": "interval", "every_seconds": 60},
                "tool": "weather",
                "inputs": {"location": "London"},
                "output_key": "weather.now",
            },
        )
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if client.get("/api/state/weather.now").status_code == 200:
                break
            time.sleep(0.05)
        assert client.get("/api/state/weather.now").json()["value"]["temperature"] == 15.2


async def test_scheduler_calls_on_minute_once_per_minute(db):
    import asyncio

    from app.runtime.scheduler import Runner, scheduler_loop

    calls = []
    task = asyncio.create_task(scheduler_loop(Runner(db), 0.01, on_minute=lambda: calls.append(1)))
    await asyncio.sleep(0.1)
    task.cancel()
    assert len(calls) == 1
