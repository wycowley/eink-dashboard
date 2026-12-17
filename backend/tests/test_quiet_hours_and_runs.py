from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import automations, llm_calls, runs
from app.db import settings as settings_repo
from app.db.database import now
from app.main import create_app
from app.models import AutomationCreate, QuietHours
from app.runtime import clock
from app.runtime.executor import run_automation
from app.runtime.scheduler import Runner, is_due


def _automation(**overrides):
    fields = {
        "name": "broken",
        "schedule": {"kind": "interval", "every_seconds": 600},
        "tool": "nope",
        "inputs": {},
        "output_key": "x",
    }
    return AutomationCreate(**(fields | overrides))


def _at(hhmm: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-04T{hhmm}:00")


def test_quiet_hours_window():
    overnight = QuietHours(enabled=True, start="22:00", end="07:00")
    assert overnight.contains(_at("23:30")) and overnight.contains(_at("06:59"))
    assert not overnight.contains(_at("07:00")) and not overnight.contains(_at("21:59"))

    daytime = QuietHours(enabled=True, start="09:00", end="17:00")
    assert daytime.contains(_at("09:00")) and not daytime.contains(_at("17:00"))

    assert not QuietHours(enabled=False).contains(_at("23:30"))
    assert not QuietHours(enabled=True, start="08:00", end="08:00").contains(_at("08:00"))


async def test_quiet_pauses_interval_but_not_cron(db):
    now_ = datetime.now(UTC)
    interval = await automations.create(db, _automation())
    cron = await automations.create(db, _automation(schedule={"kind": "cron", "expression": "* * * * *"}))
    assert not is_due(interval, now_, quiet=True)
    assert is_due(cron, now_, quiet=True)


async def test_tick_skips_interval_during_quiet_hours(db):
    a = await automations.create(db, _automation())
    runner = Runner(db)
    local = datetime.now().astimezone()
    start = (local - timedelta(minutes=5)).strftime("%H:%M")
    end = (local + timedelta(minutes=5)).strftime("%H:%M")
    await settings_repo.set_quiet_hours(db, QuietHours(enabled=True, start=start, end=end))
    assert await runner.tick() == []

    await settings_repo.set_quiet_hours(db, QuietHours(enabled=False))
    assert await runner.tick() == [a.id]


async def test_run_log_records_runs_with_llm_cost(db):
    a = await automations.create(db, _automation())
    await run_automation(db, a, triggered_by="schedule")
    [run] = await runs.list_recent(db)
    assert run.automation_name == "broken" and run.triggered_by == "schedule"
    assert run.status == "error" and "nope" in run.error and not run.changed
    assert run.tokens == 0 and run.cost_usd is None

    for tokens in (100, 50):
        await llm_calls.record(
            db, source="automation", model="m", input_tokens=tokens, cached_input_tokens=0,
            output_tokens=10, reasoning_tokens=0, duration_ms=1, cost_usd=0.01,
            automation_id=a.id, run_id=run.id,
        )
    [run] = await runs.list_recent(db)
    assert run.tokens == 170 and abs(run.cost_usd - 0.02) < 1e-9


async def test_run_log_pages_filters_and_prunes(db):
    a = await automations.create(db, _automation())
    old = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    for i, started in enumerate([old, now(), now()]):
        await runs.record(
            db, run_id=f"r{i}", automation_id=a.id, automation_name="a", triggered_by="manual",
            started_at=started, duration_ms=5, status="ok" if i else "error", changed=True,
            error=None,
        )
    page = await runs.list_recent(db, limit=2)
    assert [r.id for r in page] == ["r2", "r1"]
    assert [r.id for r in await runs.list_recent(db, before=page[-1].started_at)] == ["r0"]
    assert [r.id for r in await runs.list_recent(db, errors_only=True)] == ["r0"]

    assert await runs.prune(db, keep_days=7) == 1
    assert len(await runs.list_recent(db)) == 2


def test_api_quiet_hours_and_runs(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, scheduler_enabled=False))) as client:
        body = client.get("/api/settings/quiet-hours").json()
        assert body == {"enabled": False, "start": "22:00", "end": "07:00", "active": False}

        r = client.put("/api/settings/quiet-hours", json={"enabled": True, "start": "23:00", "end": "06:30"})
        assert r.status_code == 200 and r.json()["start"] == "23:00"
        assert client.get("/api/settings/quiet-hours").json()["end"] == "06:30"
        bad = client.put("/api/settings/quiet-hours", json={"enabled": True, "start": "25:00", "end": "06:00"})
        assert bad.status_code == 422

        assert client.get("/api/runs").json() == []


async def test_failed_run_log_write_does_not_fail_the_run(db, monkeypatch):
    a = await automations.create(db, _automation())

    async def broken_record(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(runs, "record", broken_record)
    result = await run_automation(db, a)
    assert result.status == "error"  # the tool "nope" doesn't exist; the log failure is swallowed
    assert (await automations.get(db, a.id)).last_run_status == "error"


def test_api_timezone_applies_and_persists(tmp_path):
    settings = Settings(data_dir=tmp_path, scheduler_enabled=False)
    try:
        with TestClient(create_app(settings)) as client:
            assert client.get("/api/settings/timezone").json()["timezone"] is None
            body = client.put("/api/settings/timezone", json={"timezone": "Asia/Tokyo"}).json()
            assert body["timezone"] == body["effective"] == "Asia/Tokyo"
            assert body["now"].endswith("+09:00")
            assert datetime.now().astimezone().utcoffset() == timedelta(hours=9)
            assert client.put("/api/settings/timezone", json={"timezone": "Mars/Base"}).status_code == 422

        clock.apply_timezone(None)
        with TestClient(create_app(settings)) as client:
            assert client.get("/api/settings/timezone").json()["now"].endswith("+09:00")
            assert client.put("/api/settings/timezone", json={"timezone": None}).json()["timezone"] is None
    finally:
        clock.apply_timezone(None)
