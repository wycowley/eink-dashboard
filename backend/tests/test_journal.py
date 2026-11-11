"""Services record each change in the turn's journal; without one, nothing is recorded."""

import pytest

from app.db import agent_changes, threads
from app.models import (
    AutomationCreate,
    ManualSchedule,
    PlacementCreate,
    PlacementUpdate,
    ScreenCreate,
    ScreenUpdate,
    ThreadCreate,
    WidgetCreate,
)
from app.runtime.scheduler import Runner
from app.services import automations, screens, state, widgets
from app.services.journal import Journal


@pytest.fixture
async def journal(db):
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    return Journal(db, turn.id)


@pytest.fixture
def runner(db):
    return Runner(db)


def box(widget_id, **kw):
    return PlacementCreate(widget_id=widget_id, **({"x": 0, "y": 0, "w": 100, "h": 100} | kw))


def summary(changes):
    return [(c.seq, c.entity, c.kind) for c in changes]


async def test_automation_lifecycle(db, runner, journal):
    data = AutomationCreate(
        name="weather", schedule=ManualSchedule(), tool="weather", output_key="weather.today"
    )
    a = await automations.create(db, runner, data, journal=journal)
    renamed = await automations.update(
        db, runner, a.id, data.model_copy(update={"name": "renamed"}), journal=journal
    )
    await automations.delete(db, a.id, journal=journal)

    changes = await journal.changes()
    assert summary(changes) == [
        (1, "automation", "created"),
        (2, "automation", "changed"),
        (3, "automation", "deleted"),
    ]
    assert changes[1].before["name"] == "weather"
    assert changes[1].after == renamed.model_dump(mode="json")
    assert changes[2].before["name"] == "renamed"


async def test_screen_and_placements(db, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"), journal=journal)
    screen = await screens.create(
        db, ScreenCreate(name="home", placements=[box(clock.id)]), journal=journal
    )
    [first] = screen.placements
    await screens.update(db, screen.id, ScreenUpdate(priority=2), journal=journal)
    moved = await screens.update_placement(
        db, screen.id, first.id, PlacementUpdate(x=50), journal=journal
    )
    added = await screens.add_placement(db, screen.id, box(clock.id, y=200), journal=journal)
    await screens.remove_placement(db, screen.id, added.id, journal=journal)
    await screens.delete(db, screen.id, journal=journal)

    changes = await journal.changes()
    assert summary(changes) == [
        (1, "widget", "created"),
        (2, "screen", "created"),
        (3, "screen", "changed"),
        (4, "placement", "changed"),
        (5, "placement", "created"),
        (6, "placement", "deleted"),
        (7, "screen", "deleted"),
    ]
    assert changes[3].before == {"screen_id": screen.id, "placement": first.model_dump(mode="json")}
    assert changes[3].after["placement"] == moved.model_dump(mode="json")
    # A deleted screen keeps its layout, so undo can bring it back.
    assert [p["id"] for p in changes[6].before["placements"]] == [first.id]


async def test_replace_placements_is_removes_then_adds(db, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"))
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    new = await screens.replace_placements(
        db, screen.id, [box(clock.id, x=10), box(clock.id, x=20)], journal=journal
    )

    changes = await journal.changes()
    assert [(c.entity_id, c.kind) for c in changes] == [
        (screen.placements[0].id, "deleted"),
        (new[0].id, "created"),
        (new[1].id, "created"),
    ]


async def test_state_records_only_real_changes(db, runner, journal):
    await state.set(db, runner, "note", "hi", journal=journal)
    await state.set(db, runner, "note", "hi", journal=journal)  # unchanged: not recorded
    await state.set(db, runner, "note", "bye", journal=journal)
    await state.delete(db, "note", journal=journal)

    changes = await journal.changes()
    assert summary(changes) == [
        (1, "state", "created"),
        (2, "state", "changed"),
        (3, "state", "deleted"),
    ]
    assert changes[1].before["value"] == "hi"
    assert changes[1].after["value"] == "bye"


async def test_failed_change_is_not_recorded(db, journal):
    clock = await widgets.create(db, WidgetCreate(name="clock", template="t"))
    await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    with pytest.raises(Exception):
        await widgets.delete(db, clock.id, journal=journal)  # still placed
    assert await journal.changes() == []


async def test_without_a_journal_nothing_is_recorded(db, journal):
    await widgets.create(db, WidgetCreate(name="clock", template="t"))
    rows = await db.fetchall("SELECT * FROM agent_changes")
    assert rows == []


async def test_undone_changes_leave_the_change_list(db, journal):
    a = await widgets.create(db, WidgetCreate(name="a", template="t"), journal=journal)
    await widgets.create(db, WidgetCreate(name="b", template="t"), journal=journal)
    [first, second] = await journal.changes()
    await agent_changes.mark_undone(db, first.id)

    assert [c.entity_id for c in await journal.changes()] == [second.entity_id]
    all_changes = await agent_changes.list_for_turn(db, journal.turn_id)
    assert all_changes[0].entity_id == a.id and all_changes[0].undone_at is not None
