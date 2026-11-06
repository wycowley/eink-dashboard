"""Screens and their placements.

Placements are nested under their screen and edited one at a time (a drag or
resize is a PATCH to one placement). Replacing the whole layout is a separate,
explicit PUT. Updating a screen's own fields never touches its placements.
"""

from fastapi import APIRouter, status

from app.db import placements, screens
from app.models import (
    Placement,
    PlacementCreate,
    PlacementUpdate,
    Screen,
    ScreenCreate,
    ScreenUpdate,
)

from .deps import DB
from .errors import found

router = APIRouter(prefix="/screens", tags=["screens"])


# --- screens -------------------------------------------------------------------


@router.get("")
async def list_screens(db: DB, enabled_only: bool = False) -> list[Screen]:
    return await screens.list_all(db, enabled_only=enabled_only)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_screen(db: DB, data: ScreenCreate) -> Screen:
    # 422 if a placement references a missing widget.
    return await screens.create(db, data)


@router.get("/{screen_id}")
async def get_screen(db: DB, screen_id: str) -> Screen:
    return found(await screens.get(db, screen_id), "screen", screen_id)


@router.patch("/{screen_id}")
async def update_screen(db: DB, screen_id: str, changes: ScreenUpdate) -> Screen:
    return found(await screens.update(db, screen_id, changes), "screen", screen_id)


@router.delete("/{screen_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_screen(db: DB, screen_id: str) -> None:
    """Deletes the screen and its placements; the widgets remain."""
    found(await screens.delete(db, screen_id), "screen", screen_id)


# --- placements ----------------------------------------------------------------


@router.put("/{screen_id}/placements")
async def replace_placements(
    db: DB, screen_id: str, data: list[PlacementCreate]
) -> list[Placement]:
    """Swap the whole layout (auto-arrange, undo). Placements get new ids."""
    return found(await placements.replace(db, screen_id, data), "screen", screen_id)


@router.post("/{screen_id}/placements", status_code=status.HTTP_201_CREATED)
async def add_placement(db: DB, screen_id: str, data: PlacementCreate) -> Placement:
    return found(await placements.add(db, screen_id, data), "screen", screen_id)


@router.patch("/{screen_id}/placements/{placement_id}")
async def update_placement(
    db: DB, screen_id: str, placement_id: str, changes: PlacementUpdate
) -> Placement:
    """Partial update, e.g. {x, y} after a drag. 422 if the result leaves the panel."""
    return found(
        await placements.update(db, screen_id, placement_id, changes), "placement", placement_id
    )


@router.delete("/{screen_id}/placements/{placement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_placement(db: DB, screen_id: str, placement_id: str) -> None:
    found(await placements.remove(db, screen_id, placement_id), "placement", placement_id)
