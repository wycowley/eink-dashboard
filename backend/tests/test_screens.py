import pytest
from pydantic import ValidationError

from app.db import placements, screens, widgets
from app.db.placements import UnknownWidget
from app.db.widgets import WidgetInUse
from app.models import (
    PlacementCreate,
    PlacementUpdate,
    ScreenCreate,
    ScreenOrder,
    ScreenUpdate,
    WidgetCreate,
)
from app.services import screens as service
from app.services.errors import NotFound


@pytest.fixture
async def clock(db):
    return await widgets.create(db, WidgetCreate(name="clock", template="<p>{{ state }}</p>"))


@pytest.fixture
async def mail(db):
    return await widgets.create(db, WidgetCreate(name="mail badge", template="<p>mail</p>"))


def box(widget_id, **kw):
    return PlacementCreate(widget_id=widget_id, **({"x": 0, "y": 0, "w": 100, "h": 100} | kw))


async def test_create_with_placements_in_draw_order(db, clock, mail):
    screen = await screens.create(
        db,
        ScreenCreate(
            name="home",
            placements=[
                box(mail.id, z=1, when={"key": "gmail.unread", "op": "truthy"}),
                box(clock.id),
            ],
        ),
    )
    assert [p.widget_id for p in screen.placements] == [clock.id, mail.id]  # lowest z first
    assert screen.placements[1].when.key == "gmail.unread"
    assert len({p.id for p in screen.placements}) == 2


async def test_list_ordered_by_priority(db, clock):
    await screens.create(db, ScreenCreate(name="default", placements=[box(clock.id)]))
    await screens.create(
        db,
        ScreenCreate(name="alert", priority=10, rules={"when": {"key": "x", "op": "gt", "value": 0}}),
    )
    listed = await screens.list_all(db)
    assert [s.name for s in listed] == ["alert", "default"]
    assert listed[0].rules.when.op == "gt"
    assert listed[0].placements == [] and len(listed[1].placements) == 1


async def test_screen_update_is_partial_and_keeps_placements(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home", priority=3, placements=[box(clock.id)]))
    updated = await screens.update(db, screen.id, ScreenUpdate(name="Home", enabled=False))
    assert (updated.name, updated.priority, updated.enabled) == ("Home", 3, False)
    assert updated.placements == screen.placements
    assert await screens.update(db, "missing", ScreenUpdate(name="x")) is None


async def test_add_update_remove_one_placement(db, clock, mail):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    [kept] = screen.placements

    added = await placements.add(db, screen.id, box(mail.id, x=600, w=200, h=80))
    assert added.id and added.x == 600

    # A drag sends only x/y; size and condition are untouched.
    moved = await placements.update(db, screen.id, added.id, PlacementUpdate(x=500, y=40))
    assert (moved.x, moved.y, moved.w, moved.h) == (500, 40, 200, 80)

    # Clearing a condition with an explicit null.
    await placements.update(db, screen.id, added.id, PlacementUpdate(when={"key": "k"}))
    cleared = await placements.update(db, screen.id, added.id, PlacementUpdate(when=None))
    assert cleared.when is None

    assert await placements.remove(db, screen.id, added.id)
    assert (await screens.get(db, screen.id)).placements == [kept]


async def test_placement_update_is_validated_against_stored_box(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id, x=700)]))
    pid = screen.placements[0].id
    with pytest.raises(ValidationError):  # 700 + 200 > 800
        await placements.update(db, screen.id, pid, PlacementUpdate(w=200))
    with pytest.raises(ValidationError):
        await placements.update(db, screen.id, pid, PlacementUpdate(x=None))
    assert (await screens.get(db, screen.id)).placements[0].w == 100


async def test_placements_are_scoped_to_their_screen(db, clock):
    a = await screens.create(db, ScreenCreate(name="a", placements=[box(clock.id)]))
    b = await screens.create(db, ScreenCreate(name="b"))
    pid = a.placements[0].id
    assert await placements.update(db, b.id, pid, PlacementUpdate(x=1)) is None
    assert not await placements.remove(db, b.id, pid)
    assert await placements.add(db, "missing", box(clock.id)) is None


async def test_placement_changes_bump_screen_updated_at(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home"))
    await placements.add(db, screen.id, box(clock.id))
    assert (await screens.get(db, screen.id)).updated_at > screen.updated_at


async def test_replace_swaps_whole_layout(db, clock, mail):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    new = await placements.replace(db, screen.id, [box(mail.id), box(clock.id, x=200)])
    assert [p.widget_id for p in new] == [mail.id, clock.id]
    assert screen.placements[0].id not in {p.id for p in new}
    assert (await screens.get(db, screen.id)).placements == new
    assert await placements.replace(db, "missing", []) is None


async def test_unknown_widget_rolls_back(db, clock):
    with pytest.raises(UnknownWidget):
        await screens.create(db, ScreenCreate(name="bad", placements=[box("nope")]))
    assert await screens.list_all(db) == []

    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    with pytest.raises(UnknownWidget):
        await placements.update(db, screen.id, screen.placements[0].id, PlacementUpdate(widget_id="nope"))
    with pytest.raises(UnknownWidget):
        await placements.replace(db, screen.id, [box("nope")])
    assert (await screens.get(db, screen.id)).placements == screen.placements


async def test_widget_in_use_cannot_be_deleted(db, clock):
    screen = await screens.create(db, ScreenCreate(name="home", placements=[box(clock.id)]))
    with pytest.raises(WidgetInUse) as exc:
        await widgets.delete(db, clock.id)
    assert exc.value.screen_names == ["home"]

    await screens.delete(db, screen.id)  # cascades to placements
    assert await widgets.delete(db, clock.id)


async def test_get_many_widgets(db, clock, mail):
    got = await widgets.get_many(db, [clock.id, clock.id, mail.id])
    assert got.keys() == {clock.id, mail.id}


def test_placement_must_fit_panel():
    with pytest.raises(ValidationError):
        PlacementCreate(widget_id="w", x=700, y=0, w=200, h=100)
    PlacementCreate(widget_id="w", x=0, y=0, w=800, h=480)


def test_screen_update_rejects_placements():
    with pytest.raises(ValidationError):
        ScreenUpdate.model_validate({"placements": []})


async def test_arrange_sets_priority_and_enabled(db, clock):
    a = await service.create(db, ScreenCreate(name="a", priority=5))
    b = await service.create(db, ScreenCreate(name="b", priority=1))
    c = await service.create(db, ScreenCreate(name="c", enabled=False))

    result = await service.arrange(db, ScreenOrder(enabled=[c.id, a.id], disabled=[b.id]))
    assert [(s.name, s.enabled) for s in result] == [("c", True), ("a", True), ("b", False)]

    with pytest.raises(NotFound):
        await service.arrange(db, ScreenOrder(enabled=[b.id, "missing"]))
    assert not (await service.get(db, b.id)).enabled
    with pytest.raises(ValidationError):
        ScreenOrder(enabled=[a.id], disabled=[a.id])
