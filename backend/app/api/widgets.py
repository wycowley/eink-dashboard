"""Widgets. Logic lives in `services/widgets.py`."""

from fastapi import APIRouter, status

from app.db import widgets
from app.models import Widget, WidgetCreate
from app.services import widgets as service

from .deps import DB

router = APIRouter(prefix="/widgets", tags=["widgets"])


@router.get("")
async def list_widgets(db: DB) -> list[Widget]:
    return await widgets.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_widget(db: DB, data: WidgetCreate) -> Widget:
    return await service.create(db, data)


@router.get("/{widget_id}")
async def get_widget(db: DB, widget_id: str) -> Widget:
    return await service.get(db, widget_id)


@router.put("/{widget_id}")
async def update_widget(db: DB, widget_id: str, data: WidgetCreate) -> Widget:
    return await service.update(db, widget_id, data)


@router.delete("/{widget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_widget(db: DB, widget_id: str) -> None:
    # 409 if a screen still places it.
    await service.delete(db, widget_id)
