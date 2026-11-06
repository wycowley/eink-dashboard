"""Widgets: reusable templates that screens place."""

from fastapi import APIRouter, status

from app.db import widgets
from app.models import Widget, WidgetCreate

from .deps import DB
from .errors import found

router = APIRouter(prefix="/widgets", tags=["widgets"])


@router.get("")
async def list_widgets(db: DB) -> list[Widget]:
    return await widgets.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_widget(db: DB, data: WidgetCreate) -> Widget:
    return await widgets.create(db, data)


@router.get("/{widget_id}")
async def get_widget(db: DB, widget_id: str) -> Widget:
    return found(await widgets.get(db, widget_id), "widget", widget_id)


@router.put("/{widget_id}")
async def update_widget(db: DB, widget_id: str, data: WidgetCreate) -> Widget:
    """Updates every screen that places this widget."""
    return found(await widgets.update(db, widget_id, data), "widget", widget_id)


@router.delete("/{widget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_widget(db: DB, widget_id: str) -> None:
    # 409 if any screen still places it.
    found(await widgets.delete(db, widget_id), "widget", widget_id)
