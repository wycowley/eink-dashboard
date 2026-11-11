"""Repo `restore` functions: put a row back exactly as it was, for undo."""

import pytest

from app.db import automations, placements, screens, widgets
from app.db.placements import UnknownWidget
from app.models import (
    AutomationCreate,
    IntervalSchedule,
    PlacementCreate,
    PlacementUpdate,
    ScreenCreate,
    WidgetCreate,
)


@pytest.fixture
async def clock(db):
    return await widgets.create(db, WidgetCreate(name="clock", template="<p>{{ state }}</p>"))


def box(widget_id, **kw):
    return PlacementCreate(widget_id=widget_id, **({"x": 0, "y": 0, "w": 100, "h": 100} | kw))


async def test_automation_restored_after_delete(db):
    original = await automations.create(
        db,
        AutomationCreate(
            name="weather",
            schedule=IntervalSchedule(every_seconds=600),
            tool="weather",
            output_key="weather.today",
        ),
    )
    await automations.record_run(db, original.id, "ok")
    original = await automations.get(db, original.id)
    await automations.delete(db, original.id)

    assert await automations.restore(db, original) == original


async def test_automation_restore_keeps_newer_run_status(db):
    data = AutomationCreate(
        name="weather", schedule=IntervalSchedule(every_seconds=600), tool="weather",
        output_key="weather.today",
    )
    before = await automations.create(db, data)
    await automations.update(db, before.id, data.model_copy(update={"name": "renamed"}))
    await automations.record_run(db, before.id, "error", error="boom")

    restored = await automations.restore(db, before)
    assert restored.name == "weather"
    assert restored.created_at == before.created_at
    assert (restored.last_run_status, restored.last_error) == ("error", "boom")


async def test_widget_restored_after_update_and_delete(db, clock):
    await widgets.update(db, clock.id, WidgetCreate(name="clock", template="changed"))
    assert await widgets.restore(db, clock) == clock

    await widgets.delete(db, clock.id)
    assert await widgets.restore(db, clock) == clock


async def test_screen_restored_with_original_placement_ids(db, clock):
    original = await screens.create(
        db, ScreenCreate(name="home", placements=[box(clock.id, z=1), box(clock.id, x=200)])
    )
    await screens.delete(db, original.id)  # cascades to placements
    assert await screens.get(db, original.id) is None

    assert await screens.restore(db, original) == original


async def test_screen_restore_replaces_current_layout(db, clock):
    original = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    await placements.replace(db, original.id, [box(clock.id, x=300), box(clock.id, y=300)])

    assert await screens.restore(db, original) == original


async def test_placement_restored_after_update_and_remove(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    [placement] = screen.placements

    await placements.update(db, screen.id, placement.id, PlacementUpdate(x=50))
    assert await placements.restore(db, screen.id, placement) == placement
    assert (await screens.get(db, screen.id)).placements == [placement]

    await placements.remove(db, screen.id, placement.id)
    await placements.restore(db, screen.id, placement)
    assert (await screens.get(db, screen.id)).placements == [placement]


async def test_placement_restore_needs_screen_and_widget(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    [placement] = screen.placements

    assert await placements.restore(db, "nope", placement) is None
    with pytest.raises(UnknownWidget):
        await placements.restore(db, screen.id, placement.model_copy(update={"widget_id": "gone"}))
