import asyncio
import io
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config import PANEL_HEIGHT, PANEL_WIDTH, Settings
from app.db import screens as screen_repo
from app.display import frames as frames_module
from app.display.driver import open_driver
from app.display.frames import RECAPTURE_EVERY
from app.display.loop import Display
from app.display.refresh import MAX_IDLE, Refresh, byte_aligned, decide, full_due
from app.display.selection import Selector
from app.main import create_app
from app.models import ScreenCreate, ScreenUpdate

# 9:00 local time, so hour boundaries don't depend on the machine's time zone.
T0 = datetime(2026, 11, 20, 9, 0).astimezone()
SIZE = (PANEL_WIDTH, PANEL_HEIGHT)


def frame(*boxes) -> Image.Image:
    image = Image.new("1", SIZE, 1)
    for box in boxes:
        ImageDraw.Draw(image).rectangle(box, fill=0)
    return image


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_decide():
    blank, dot = frame(), frame((10, 20, 12, 22))
    args = dict(partials_since_full=0, last_full_at=T0, last_refresh_at=T0, now=T0)
    assert decide(None, blank, **args) == Refresh("full", (0, 0, *SIZE))
    assert decide(blank, blank, **args) is None
    assert decide(blank, blank, **args, force_full=True).kind == "full"
    assert decide(blank, dot, **args) == Refresh("partial", (8, 20, 16, 23))
    next_hour = {**args, "partials_since_full": 3, "now": T0 + timedelta(minutes=60)}
    assert decide(blank, dot, **next_hour).kind == "full"
    assert decide(blank, blank, **next_hour).kind == "full"
    idle = {**args, "now": T0 + MAX_IDLE}
    assert decide(blank, blank, **idle) == Refresh("full", (0, 0, *SIZE))


def test_full_due_on_clock_boundaries():
    hour = timedelta(hours=1)
    assert not full_due(5, T0, T0 + timedelta(minutes=59), hour)
    assert full_due(5, T0 + timedelta(minutes=59), T0 + timedelta(minutes=60), hour)
    assert not full_due(0, T0, T0 + timedelta(hours=3), hour)
    # Two-hour periods from midnight: 8–10, 10–12.
    assert not full_due(5, T0, T0 + timedelta(minutes=59), timedelta(hours=2))
    assert full_due(5, T0, T0 + timedelta(hours=1), timedelta(hours=2))


def test_byte_aligned():
    assert byte_aligned((3, 0, 9, 1), 800) == (0, 0, 16, 1)
    assert byte_aligned((795, 0, 800, 1), 800) == (792, 0, 800, 1)


def test_open_driver_off_the_pi(tmp_path):
    assert open_driver(Settings(data_dir=tmp_path)) is None
    assert open_driver(Settings(data_dir=tmp_path, display_driver="mock")).name == "mock"


class FakeDriver:
    name = "fake"

    def __init__(self):
        self.calls = []
        self.fail = False

    def full(self, image):
        if self.fail:
            raise RuntimeError("panel unplugged")
        self.calls.append(("full", None))

    def partial(self, image, prev, box):
        self.calls.append(("partial", box))

    def sleep(self):
        self.calls.append(("sleep", None))

    def close(self):
        self.calls.append(("close", None))


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture
def shots(monkeypatch):
    """Screenshots taken; each returns the next queued frame (or a blank one)."""
    taken, queued = [], []

    async def fake_screenshot(html, levels=2):
        taken.append(html)
        return png(queued.pop(0) if queued else frame())

    @asynccontextmanager
    async def no_browser():
        yield

    monkeypatch.setattr(frames_module, "take_screenshot", fake_screenshot)
    monkeypatch.setattr(frames_module, "keep_browser", no_browser)
    return taken, queued


@pytest.fixture
async def display(db):
    await screen_repo.create(db, ScreenCreate(name="home", priority=1))
    clock = Clock()
    panel = Display(
        db, Selector(db, clock), FakeDriver(), now=clock
    )
    yield panel, clock
    await panel.close()


async def test_skips_screenshot_when_nothing_changed(display, shots):
    panel, clock = display
    taken, queued = shots
    assert (await panel.update()).kind == "full"
    assert await panel.update() is None
    assert len(taken) == 1

    clock.now += RECAPTURE_EVERY
    queued.append(frame((0, 0, 3, 3)))
    assert (await panel.update()) == Refresh("partial", (0, 0, 8, 4))
    assert len(taken) == 2
    assert [kind for kind, _ in panel.driver.calls] == ["full", "partial"]
    assert panel.status().partials_since_full == 1


async def test_full_on_the_hour_without_new_content(display, shots):
    panel, clock = display
    taken, queued = shots
    await panel.update()
    clock.now += timedelta(minutes=30)
    queued.append(frame((0, 0, 3, 3)))
    panel._shown_key = None  # the screen's HTML changed
    assert (await panel.update()).kind == "partial"
    clock.now += timedelta(minutes=30)
    queued.append(frame((0, 0, 3, 3)))
    assert (await panel.update()).kind == "full"
    clock.now += timedelta(minutes=60)
    queued.append(frame((0, 0, 3, 3)))
    assert await panel.update() is None  # no partials since


async def test_force_full(display, shots):
    panel, _ = display
    await panel.update()
    panel.poke(full=True)
    assert (await panel.update()).kind == "full"
    assert panel.status().last_refresh_kind == "full"


async def test_failed_refresh_is_retried_in_full(display, shots):
    panel, _ = display
    panel.driver.fail = True
    with pytest.raises(RuntimeError):
        await panel.update()
    panel.driver.fail = False
    assert (await panel.update()).kind == "full"


def titles(taken):
    return [html.split("<title>")[1].split("<")[0] for html in taken]


async def add_screens(panel, *names):
    for i, name in enumerate(names):
        await screen_repo.create(panel.frames.db, ScreenCreate(name=name, priority=-i))


async def test_dots_follow_the_active_screen(display, shots):
    panel, _ = display
    await panel.update()
    assert 'class="screen-dots"' not in panel._shown_key[1]

    await add_screens(panel, "second")
    await panel.update()
    assert "<i class=active></i><i></i>" in panel._shown_key[1]
    await panel.selector.step(1)
    await panel.update()
    assert "<i></i><i class=active></i>" in panel._shown_key[1]


async def test_other_screens_are_captured_after_the_active_one(display, shots, monkeypatch):
    panel, _ = display
    taken, queued = shots
    await add_screens(panel, "b", "c", "d", "e")
    queued += [frame(), frame((0, 0, 3, 3))]
    original, taken_at_push = panel._push, []

    def push(*args):
        taken_at_push.append(titles(taken))
        original(*args)

    monkeypatch.setattr(panel, "_push", push)
    await panel.update()
    assert taken_at_push == [["home"]]
    await panel.frames.prepared()
    assert titles(taken) == ["home", "b", "e", "c", "d"]

    # Ready: no screenshot needed, and nothing left to prepare.
    await panel.selector.step(1)
    assert (await panel.update()).kind == "partial"
    await panel.frames.prepared()
    assert panel._shown_key[1] == taken[1]
    assert len(taken) == 5


async def test_background_captures_wait_for_an_update(display, shots):
    panel, _ = display
    taken, _ = shots
    await add_screens(panel, "b")
    with panel.frames.paused():
        panel.frames.prepare_others()
        await asyncio.sleep(0.05)
        assert taken == []
    await panel.frames.prepared()
    assert titles(taken) == ["b"]


async def test_changed_or_old_frames_are_recaptured(display, shots):
    panel, clock = display
    taken, _ = shots
    await add_screens(panel, "b")
    await panel.update()
    await panel.frames.prepared()
    screen = (await panel.selector.active()).screens[1]
    await screen_repo.update(panel.frames.db, screen.id, ScreenUpdate(name="b2"))
    await panel.selector.step(1)
    await panel.update()
    assert titles(taken) == ["home", "b", "b2"]

    clock.now += RECAPTURE_EVERY
    await panel.update()
    await panel.frames.prepared()
    assert sorted(titles(taken)[3:]) == ["b2", "home"]


async def test_a_screen_that_fails_to_capture_is_skipped(display, shots, monkeypatch):
    panel, _ = display
    taken, _ = shots
    fake = frames_module.take_screenshot

    async def flaky(html, levels=2):
        if "<title>b<" in html:
            raise RuntimeError("boom")
        return await fake(html, levels)

    monkeypatch.setattr(frames_module, "take_screenshot", flaky)
    await add_screens(panel, "b", "c")
    await panel.update()
    await panel.frames.prepared()
    assert titles(taken) == ["home", "c"]


async def test_panel_sleeps_once_idle(display, shots):
    panel, _ = display
    panel.sleep_after = 0.1
    kinds = lambda: [kind for kind, _ in panel.driver.calls]
    await panel.update()
    await asyncio.sleep(0.05)
    panel.poke(full=True)
    await panel.update()
    await asyncio.sleep(0.07)
    assert kinds() == ["full", "full"]
    await asyncio.sleep(0.1)
    assert kinds() == ["full", "full", "sleep"]
    panel.poke(full=True)
    await panel.update()
    await panel.close()
    assert kinds()[3:] == ["full", "sleep", "close"]


async def test_switch_during_screenshot_skips_the_old_screen(display, shots, monkeypatch):
    panel, _ = display
    await screen_repo.create(panel.frames.db, ScreenCreate(name="second", priority=0))
    taken = []

    async def switching_screenshot(html, levels=2):
        taken.append(html)
        if len(taken) == 1:
            await panel.selector.step(1)
        return png(frame())

    monkeypatch.setattr(frames_module, "take_screenshot", switching_screenshot)
    panel.poke(full=True)
    assert await panel.update() is None
    assert panel.driver.calls == []
    assert panel._wake.is_set()
    assert (await panel.update()).kind == "full"
    assert "<title>second</title>" in taken[-1]


async def test_loop_waits_and_wakes_on_poke(display, shots):
    panel, _ = display
    updates = []
    original = panel.update

    async def counted():
        updates.append(1)
        return await original()

    panel.update = counted
    task = asyncio.create_task(panel.run())
    await asyncio.sleep(0.05)
    assert len(updates) == 1
    panel.poke()
    await asyncio.sleep(0.05)
    assert len(updates) == 2
    task.cancel()


async def test_loop_survives_errors(display, shots):
    panel, _ = display
    panel.driver.fail = True
    task = asyncio.create_task(panel.run())
    await asyncio.sleep(0.05)
    assert panel.status().error == "panel unplugged"
    panel.driver.fail = False
    panel.poke()
    await asyncio.sleep(0.05)
    assert panel.status().error is None
    assert panel.status().last_refresh_kind == "full"
    task.cancel()


def test_refresh_api_with_mock_panel(tmp_path, monkeypatch):
    async def fake_screenshot(html, levels=2):
        return png(frame())

    monkeypatch.setattr(frames_module, "take_screenshot", fake_screenshot)
    settings = Settings(data_dir=tmp_path, scheduler_enabled=False, display_driver="mock")
    with TestClient(create_app(settings)) as client:
        client.post("/api/screens", json={"name": "a"})
        status = client.post("/api/display/refresh", params={"full": True}).json()
        assert status["panel"]["driver"] == "mock"
    assert (tmp_path / "display.png").exists()


def test_app_starts_when_panel_fails(tmp_path, monkeypatch):
    import app.main as main

    def broken(settings):
        raise ModuleNotFoundError("No module named 'gpiozero'")

    monkeypatch.setattr(main, "open_driver", broken)
    settings = Settings(data_dir=tmp_path, scheduler_enabled=False)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/display").json()["panel"] is None
