"""Widgets: templates placed on screens."""

from app.db import widgets
from app.db.database import Database
from app.models import Widget, WidgetCreate
from app.models.widget import WidgetPatch

from .errors import NotFound
from .journal import Journal, record


async def get(db: Database, widget_id: str) -> Widget:
    widget = await widgets.get(db, widget_id)
    if widget is None:
        raise NotFound("widget", widget_id)
    return widget


async def create(db: Database, data: WidgetCreate, *, journal: Journal | None = None) -> Widget:
    widget = await widgets.create(db, data)
    await record(journal, "widget", widget.id, None, widget)
    return widget


async def update(
    db: Database, widget_id: str, data: WidgetCreate, *, journal: Journal | None = None
) -> Widget:
    before = await get(db, widget_id)
    widget = await widgets.update(db, widget_id, data)
    if widget is None:
        raise NotFound("widget", widget_id)
    await record(journal, "widget", widget_id, before, widget)
    return widget


async def patch(
    db: Database, widget_id: str, changes: WidgetPatch, *, journal: Journal | None = None
) -> Widget:
    current = await get(db, widget_id)
    fields = current.model_dump(include=set(WidgetCreate.model_fields))
    fields.update(changes.model_dump(exclude_unset=True))
    return await update(db, widget_id, WidgetCreate.model_validate(fields), journal=journal)


async def delete(db: Database, widget_id: str, *, journal: Journal | None = None) -> None:
    """Raises `WidgetInUse` if a screen still places it."""
    before = await get(db, widget_id)
    if not await widgets.delete(db, widget_id):
        raise NotFound("widget", widget_id)
    await record(journal, "widget", widget_id, before, None)
