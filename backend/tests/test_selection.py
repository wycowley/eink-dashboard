from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import screens as screen_repo
from app.db import state as state_repo
from app.display.selection import PIN_DURATION, Selector
from app.main import create_app
from app.models import ScreenCreate
from app.runtime.clock import time_values, write_time

T0 = datetime(2026, 11, 13, 9, 30, tzinfo=UTC)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
async def screens(db):
    home = await screen_repo.create(db, ScreenCreate(name="home", priority=10))
    calendar = await screen_repo.create(db, ScreenCreate(name="calendar", priority=5))
    train = await screen_repo.create(
        db,
        ScreenCreate(name="train", priority=1, rules={"when": {"key": "train.soon", "op": "truthy"}}),
    )
    await screen_repo.create(db, ScreenCreate(name="off", priority=99, enabled=False))
    return home, calendar, train


async def test_home_then_trigger(db, screens, clock):
    home, _, train = screens
    selector = Selector(db, clock)
    choice = await selector.active()
    assert (choice.screen.id, choice.reason) == (home.id, "home")
    assert [s.name for s in choice.screens] == ["home", "calendar", "train"]

    await state_repo.write(db, "train.soon", True)
    choice = await selector.active()
    assert (choice.screen.id, choice.reason) == (train.id, "triggered")


async def test_pin_lasts_fifteen_minutes(db, screens, clock):
    home, calendar, _ = screens
    selector = Selector(db, clock)
    choice = await selector.pin(calendar.id)
    assert (choice.screen.id, choice.reason, choice.pinned_until) == (
        calendar.id, "pinned", T0 + PIN_DURATION,
    )
    clock.now = T0 + PIN_DURATION - timedelta(seconds=1)
    assert (await selector.active()).screen.id == calendar.id
    clock.now = T0 + PIN_DURATION
    assert (await selector.active()).screen.id == home.id


async def test_new_trigger_ends_pin_but_existing_one_does_not(db, screens, clock):
    _, calendar, train = screens
    selector = Selector(db, clock)

    await selector.pin(calendar.id)
    await state_repo.write(db, "train.soon", True)
    assert (await selector.active()).screen.id == train.id
    # The pin is gone, not just overridden.
    await state_repo.write(db, "train.soon", False)
    assert (await selector.active()).reason == "home"

    await state_repo.write(db, "train.soon", True)
    await selector.pin(calendar.id)
    assert (await selector.active()).screen.id == calendar.id


async def test_step_wraps_and_skips_disabled(db, screens, clock):
    home, calendar, train = screens
    selector = Selector(db, clock)
    assert (await selector.step(1)).screen.id == calendar.id
    assert (await selector.step(1)).screen.id == train.id
    assert (await selector.step(1)).screen.id == home.id
    assert (await selector.step(-1)).screen.id == train.id


async def test_pin_unknown_or_disabled(db, screens, clock):
    selector = Selector(db, clock)
    assert await selector.pin("missing") is None
    off = next(s for s in await screen_repo.list_all(db) if s.name == "off")
    assert await selector.pin(off.id) is None


async def test_no_screens(db, clock):
    selector = Selector(db, clock)
    choice = await selector.step(1)
    assert (choice.screen, choice.reason) == (None, "none")


async def test_time_state(db):
    now = datetime(2026, 11, 14, 7, 5)
    assert time_values(now) == {
        "time.minute": 5, "time.hour": 7, "time.date": "2026-11-14", "time.weekday": 5,
    }
    assert set(await write_time(db, now)) == set(time_values(now))
    assert await write_time(db, now.replace(minute=6)) == ["time.minute"]
    assert (await state_repo.get(db, "time.minute")).source == "system.clock"


def test_display_api(tmp_path):
    settings = Settings(data_dir=tmp_path, scheduler_enabled=False)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/display").json() == {
            "screen_id": None, "reason": "none", "pinned_until": None, "screens": [],
            "panel": None,
        }
        a = client.post("/api/screens", json={"name": "a", "priority": 2}).json()
        b = client.post("/api/screens", json={"name": "b"}).json()

        status = client.get("/api/display").json()
        assert (status["screen_id"], status["reason"]) == (a["id"], "home")
        assert [s["name"] for s in status["screens"]] == ["a", "b"]

        pinned = client.put("/api/display/pin", json={"screen_id": b["id"]}).json()
        assert (pinned["screen_id"], pinned["reason"]) == (b["id"], "pinned")
        assert pinned["pinned_until"] is not None
        assert client.put("/api/display/pin", json={"screen_id": "nope"}).status_code == 404

        assert client.post("/api/display/next").json()["screen_id"] == a["id"]
        assert client.post("/api/display/previous").json()["screen_id"] == b["id"]
        assert client.delete("/api/display/pin").json()["reason"] == "home"

        order = {"enabled": [b["id"]], "disabled": [a["id"]]}
        arranged = client.put("/api/screens/order", json=order).json()
        assert [(s["name"], s["enabled"]) for s in arranged] == [("b", True), ("a", False)]
        assert client.get("/api/display").json()["screen_id"] == b["id"]
        bad = {"enabled": [b["id"]], "disabled": [b["id"]]}
        assert client.put("/api/screens/order", json=bad).status_code == 422
