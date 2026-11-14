"""Screens and their placements (edited one at a time)."""

from typing import Any

from app.db import placements, screens
from app.db.database import Database
from app.models import (
    Placement,
    PlacementCreate,
    PlacementUpdate,
    Screen,
    ScreenCreate,
    ScreenOrder,
    ScreenUpdate,
)

from .errors import NotFound
from .journal import Journal, record


async def get(db: Database, screen_id: str) -> Screen:
    screen = await screens.get(db, screen_id)
    if screen is None:
        raise NotFound("screen", screen_id)
    return screen


async def create(db: Database, data: ScreenCreate, *, journal: Journal | None = None) -> Screen:
    screen = await screens.create(db, data)
    await record(journal, "screen", screen.id, None, screen)
    return screen


async def update(
    db: Database, screen_id: str, changes: ScreenUpdate, *, journal: Journal | None = None
) -> Screen:
    """Never touches the screen's placements."""
    before = await get(db, screen_id)
    screen = await screens.update(db, screen_id, changes)
    if screen is None:
        raise NotFound("screen", screen_id)
    await record(journal, "screen", screen_id, before, screen)
    return screen


async def arrange(
    db: Database, order: ScreenOrder, *, journal: Journal | None = None
) -> list[Screen]:
    """Sets priority and enabled from list position. Returns all screens."""
    # Checked up front so an unknown id changes nothing.
    for screen_id in order.enabled + order.disabled:
        await get(db, screen_id)
    for group, enabled in ((order.enabled, True), (order.disabled, False)):
        for i, screen_id in enumerate(group):
            current = await get(db, screen_id)
            priority = len(group) - i
            if (current.priority, current.enabled) != (priority, enabled):
                await update(
                    db, screen_id, ScreenUpdate(priority=priority, enabled=enabled), journal=journal
                )
    return await screens.list_all(db)


async def delete(db: Database, screen_id: str, *, journal: Journal | None = None) -> None:
    """Its placements go with it."""
    before = await get(db, screen_id)
    if not await screens.delete(db, screen_id):
        raise NotFound("screen", screen_id)
    # `before` carries the placements, so undo brings them back too.
    await record(journal, "screen", screen_id, before, None)


# --- placements ----------------------------------------------------------------


def _placement_value(screen_id: str, placement: Placement) -> dict[str, Any]:
    """A placement as journaled: undo needs to know its screen."""
    return {"screen_id": screen_id, "placement": placement.model_dump(mode="json")}


async def replace_placements(
    db: Database, screen_id: str, data: list[PlacementCreate], *, journal: Journal | None = None
) -> list[Placement]:
    """Placements get new ids. Journaled as a removal of each old one and an
    addition of each new one."""
    before = await screens.get(db, screen_id)
    created = await placements.replace(db, screen_id, data)
    if before is None or created is None:
        raise NotFound("screen", screen_id)
    for old in before.placements:
        await record(journal, "placement", old.id, _placement_value(screen_id, old), None)
    for new in created:
        await record(journal, "placement", new.id, None, _placement_value(screen_id, new))
    return created


async def add_placement(
    db: Database, screen_id: str, data: PlacementCreate, *, journal: Journal | None = None
) -> Placement:
    placement = await placements.add(db, screen_id, data)
    if placement is None:
        raise NotFound("screen", screen_id)
    await record(journal, "placement", placement.id, None, _placement_value(screen_id, placement))
    return placement


async def _get_placement(db: Database, screen_id: str, placement_id: str) -> Placement:
    screen = await screens.get(db, screen_id)
    for placement in screen.placements if screen else []:
        if placement.id == placement_id:
            return placement
    raise NotFound("placement", placement_id)


async def update_placement(
    db: Database,
    screen_id: str,
    placement_id: str,
    changes: PlacementUpdate,
    *,
    journal: Journal | None = None,
) -> Placement:
    """Raises `ValidationError` if the result leaves the panel."""
    before = await _get_placement(db, screen_id, placement_id)
    placement = await placements.update(db, screen_id, placement_id, changes)
    if placement is None:
        raise NotFound("placement", placement_id)
    await record(
        journal,
        "placement",
        placement_id,
        _placement_value(screen_id, before),
        _placement_value(screen_id, placement),
    )
    return placement


async def remove_placement(
    db: Database, screen_id: str, placement_id: str, *, journal: Journal | None = None
) -> None:
    before = await _get_placement(db, screen_id, placement_id)
    if not await placements.remove(db, screen_id, placement_id):
        raise NotFound("placement", placement_id)
    await record(journal, "placement", placement_id, _placement_value(screen_id, before), None)
