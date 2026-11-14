"""Screens and their placements (nested, edited one at a time). Logic lives in
`services/screens.py`."""

from fastapi import APIRouter, status

from app.db import screens
from app.models import (
    Placement,
    PlacementCreate,
    PlacementUpdate,
    Screen,
    ScreenCreate,
    ScreenOrder,
    ScreenUpdate,
)
from app.services import screens as service

from .deps import DB

router = APIRouter(prefix="/screens", tags=["screens"])


@router.get("")
async def list_screens(db: DB, enabled_only: bool = False) -> list[Screen]:
    return await screens.list_all(db, enabled_only=enabled_only)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_screen(db: DB, data: ScreenCreate) -> Screen:
    return await service.create(db, data)


@router.put("/order")
async def arrange_screens(db: DB, order: ScreenOrder) -> list[Screen]:
    """Reorders and enables or disables screens in one go. Returns all screens."""
    return await service.arrange(db, order)


@router.get("/{screen_id}")
async def get_screen(db: DB, screen_id: str) -> Screen:
    return await service.get(db, screen_id)


@router.patch("/{screen_id}")
async def update_screen(db: DB, screen_id: str, changes: ScreenUpdate) -> Screen:
    return await service.update(db, screen_id, changes)


@router.delete("/{screen_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_screen(db: DB, screen_id: str) -> None:
    await service.delete(db, screen_id)


@router.put("/{screen_id}/placements")
async def replace_placements(
    db: DB, screen_id: str, data: list[PlacementCreate]
) -> list[Placement]:
    """Placements get new ids."""
    return await service.replace_placements(db, screen_id, data)


@router.post("/{screen_id}/placements", status_code=status.HTTP_201_CREATED)
async def add_placement(db: DB, screen_id: str, data: PlacementCreate) -> Placement:
    return await service.add_placement(db, screen_id, data)


@router.patch("/{screen_id}/placements/{placement_id}")
async def update_placement(
    db: DB, screen_id: str, placement_id: str, changes: PlacementUpdate
) -> Placement:
    """422 if the result leaves the panel."""
    return await service.update_placement(db, screen_id, placement_id, changes)


@router.delete("/{screen_id}/placements/{placement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_placement(db: DB, screen_id: str, placement_id: str) -> None:
    await service.remove_placement(db, screen_id, placement_id)
