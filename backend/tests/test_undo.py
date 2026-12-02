"""Undoing a turn: everything goes back as it was, unless edited since."""

import asyncio

import pytest

from app.db import agent_changes, automations as automations_db, screens as screens_db
from app.db import state as state_db, threads, widgets as widgets_db
from app.models import (
    AutomationCreate,
    ManualSchedule,
    OnChangeSchedule,
    PlacementCreate,
    PlacementUpdate,
    ScreenCreate,
    ScreenUpdate,
    ThreadCreate,
    WidgetCreate,
)
from app.runtime.executor import source_for
from app.runtime.scheduler import Runner
from app.services import automations, screens, state, widgets
from app.services.journal import Journal
from app.services.undo import EDITED_SINCE, undo_turn


@pytest.fixture
async def journal(db):
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    return Journal(db, turn.id)


@pytest.fixture
def runner(db):
    return Runner(db)


async def undo(db, runner, journal):
    return await undo_turn(db, runner, journal.turn_id)


def box(widget_id, **kw):
    return PlacementCreate(widget_id=widget_id, **({"x": 0, "y": 0, "w": 100, "h": 100} | kw))


def auto(name="weather", output_key="weather.today", schedule=None):
    return AutomationCreate(
        name=name, schedule=schedule or ManualSchedule(), tool="weather", output_key=output_key
    )


async def test_undo_create_update_delete(db, runner, journal):
    kept = await widgets.create(db, WidgetCreate(name="kept", template="t"))
    gone = await widgets.create(db, WidgetCreate(name="gone", template="t"))

    made = await widgets.create(db, WidgetCreate(name="new", template="t"), journal=journal)
    await widgets.update(db, kept.id, WidgetCreate(name="kept", template="x"), journal=journal)
    await widgets.delete(db, gone.id, journal=journal)

    result = await undo(db, runner, journal)
    assert [c.kind for c in result.undone] == ["deleted", "changed", "created"]
    assert result.skipped == []
    assert await widgets_db.get(db, made.id) is None
    assert await widgets_db.get(db, kept.id) == kept
    assert await widgets_db.get(db, gone.id) == gone
    assert await journal.changes() == []


async def test_undo_twice_does_nothing_more(db, runner, journal):
    await widgets.create(db, WidgetCreate(name="new", template="t"), journal=journal)
    await undo(db, runner, journal)
    result = await undo(db, runner, journal)
    assert result.undone == [] and result.skipped == []


async def test_edited_since_is_skipped(db, runner, journal):
    w = await widgets.create(db, WidgetCreate(name="new", template="t"), journal=journal)
    await widgets.update(db, w.id, WidgetCreate(name="new", template="by hand"))

    result = await undo(db, runner, journal)
    assert result.undone == []
    assert [s.reason for s in result.skipped] == [EDITED_SINCE]
    assert (await widgets_db.get(db, w.id)).template == "by hand"


async def test_deleted_screen_comes_back_with_its_layout(db, runner, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"))
    screen = await screens.create(
        db, ScreenCreate(name="home", placements=[box(clock.id), box(clock.id, x=200)])
    )
    await screens.delete(db, screen.id, journal=journal)

    await undo(db, runner, journal)
    assert await screens_db.get(db, screen.id) == screen


async def test_screen_edit_undo_keeps_hand_made_layout(db, runner, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"))
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    await screens.update(db, screen.id, ScreenUpdate(priority=5), journal=journal)
    [p] = screen.placements

    result = await undo(db, runner, journal)
    assert result.skipped == []
    restored = await screens_db.get(db, screen.id)
    assert restored.priority == 0 and restored.placements == [p]


async def test_whole_layout_turn_undone_in_reverse(db, runner, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"), journal=journal)
    screen = await screens.create(
        db, ScreenCreate(name="home", placements=[box(clock.id)]), journal=journal
    )
    [first] = screen.placements
    await screens.update_placement(db, screen.id, first.id, PlacementUpdate(x=50), journal=journal)
    await screens.add_placement(db, screen.id, box(clock.id, y=200), journal=journal)
    await screens.replace_placements(db, screen.id, [box(clock.id, x=300)], journal=journal)
    await screens.update(db, screen.id, ScreenUpdate(name="renamed"), journal=journal)

    result = await undo(db, runner, journal)
    assert result.skipped == []
    # The widget could only go once the screen placing it was gone.
    assert await screens_db.get(db, screen.id) is None
    assert await widgets_db.get(db, clock.id) is None


async def test_widget_placed_by_hand_is_not_deleted(db, runner, journal):
    w = await widgets.create(db, WidgetCreate(name="new", template="t"), journal=journal)
    await screens.create(db, ScreenCreate(name="mine", placements=[box(w.id)]))

    result = await undo(db, runner, journal)
    [skipped] = result.skipped
    assert "used by screens" in skipped.reason
    # Still pending: undo can be tried again once it's unplaced.
    assert len(await journal.changes()) == 1


async def test_placement_on_deleted_screen_is_skipped(db, runner, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"))
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    [p] = screen.placements
    await screens.remove_placement(db, screen.id, p.id, journal=journal)
    await screens_db.delete(db, screen.id)

    result = await undo(db, runner, journal)
    assert [s.reason for s in result.skipped] == ["its screen no longer exists"]


async def test_created_automation_takes_its_output_with_it(db, runner, journal):
    a = await automations.create(db, runner, auto(), journal=journal)
    await state_db.write(db, "weather.today", {"temp": 20}, source=source_for(a.id))
    await automations_db.record_run(db, a.id, "ok")  # runtime fields don't count as edits

    result = await undo(db, runner, journal)
    assert result.skipped == []
    assert await automations_db.get(db, a.id) is None
    assert await state_db.get(db, "weather.today") is None


async def test_created_automation_leaves_someone_elses_value(db, runner, journal):
    a = await automations.create(db, runner, auto(), journal=journal)
    await state_db.write(db, "weather.today", "typed by hand", source="user")

    await undo(db, runner, journal)
    assert await automations_db.get(db, a.id) is None
    assert (await state_db.get(db, "weather.today")).value == "typed by hand"


async def test_undo_waits_for_a_running_automation(db, runner, journal):
    a = await automations.create(db, runner, auto(), journal=journal)
    order = []

    async def fake_run():
        async with runner.hold(a.id):
            order.append("run started")
            await asyncio.sleep(0.05)
            await state_db.write(db, "weather.today", 1, source=source_for(a.id))
            order.append("run finished")

    run = asyncio.create_task(fake_run())
    await asyncio.sleep(0)
    await undo(db, runner, journal)
    order.append("undone")
    await run

    assert order == ["run started", "run finished", "undone"]
    assert await state_db.get(db, "weather.today") is None


async def test_restore_that_would_loop_is_skipped(db, runner, journal):
    a = await automations.create(db, runner, auto("a", "a.out"))
    b = await automations.create(
        db, runner, auto("b", "b.out", OnChangeSchedule(keys=["a.out"])), journal=journal
    )
    await automations.delete(db, b.id, journal=journal)
    # By hand: `a` now watches b's output, so bringing `b` back would loop.
    await automations.update(db, runner, a.id, auto("a", "a.out", OnChangeSchedule(keys=["b.out"])))

    result = await undo(db, runner, journal)
    # Its create is skipped too: `b` isn't there to remove.
    restore, remove = result.skipped
    assert restore.change.kind == "deleted"
    assert "trigger each other forever" in restore.reason
    assert remove.change.kind == "created"


async def test_state_undo(db, runner, journal):
    await state_db.write(db, "note", "before", source="user")
    await state.set(db, runner, "note", "agent", source="agent", journal=journal)
    await state.set(db, runner, "fresh", 1, source="agent", journal=journal)

    await undo(db, runner, journal)
    entry = await state_db.get(db, "note")
    assert (entry.value, entry.source) == ("before", "user")
    assert await state_db.get(db, "fresh") is None


async def test_undone_changes_are_marked(db, runner, journal):
    await widgets.create(db, WidgetCreate(name="new", template="t"), journal=journal)
    await undo(db, runner, journal)
    [change] = await agent_changes.list_for_turn(db, journal.turn_id)
    assert change.undone_at is not None


async def test_an_old_http_tool_isnt_brought_back(db, runner, journal):
    old = {"id": "t1", "name": "old", "kind": "http", "config": {"url": "https://a.test/"}}
    await agent_changes.add(db, journal.turn_id, "tool", "t1", old, None)
    result = await undo(db, runner, journal)
    assert [s.reason for s in result.skipped] == ["tools of that kind no longer exist"]
