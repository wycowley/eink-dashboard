from app.models import Widget, WidgetCreate

from . import placements
from .database import Database, new_id, now


class WidgetInUse(Exception):
    def __init__(self, widget_id: str, screen_names: list[str]):
        self.widget_id = widget_id
        self.screen_names = screen_names
        super().__init__(f"widget {widget_id} is used by screens: {', '.join(screen_names)}")


def _row_to_widget(row) -> Widget:
    return Widget(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        template=row["template"],
        default_w=row["default_w"],
        default_h=row["default_h"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _values(data: WidgetCreate) -> tuple:
    return (data.name, data.description, data.template, data.default_w, data.default_h)


async def create(db: Database, data: WidgetCreate) -> Widget:
    widget_id, ts = new_id(), now()
    await db.execute(
        "INSERT INTO widgets (id, name, description, template, default_w, default_h, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (widget_id, *_values(data), ts, ts),
    )
    return await get(db, widget_id)


async def restore(db: Database, widget: Widget) -> Widget:
    """Put a widget back as it was, keeping its id (undo)."""
    await db.execute(
        "INSERT INTO widgets (id, name, description, template, default_w, default_h, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
        "description = excluded.description, template = excluded.template, "
        "default_w = excluded.default_w, default_h = excluded.default_h, "
        "updated_at = excluded.updated_at",
        (widget.id, *_values(widget), widget.created_at.isoformat(), widget.updated_at.isoformat()),
    )
    return await get(db, widget.id)


async def get(db: Database, widget_id: str) -> Widget | None:
    row = await db.fetchone("SELECT * FROM widgets WHERE id = ?", (widget_id,))
    return _row_to_widget(row) if row else None


async def get_many(db: Database, widget_ids: list[str]) -> dict[str, Widget]:
    """Keyed by id."""
    ids = list(dict.fromkeys(widget_ids))
    if not ids:
        return {}
    rows = await db.fetchall(
        f"SELECT * FROM widgets WHERE id IN ({','.join('?' * len(ids))})", ids
    )
    return {r["id"]: _row_to_widget(r) for r in rows}


async def list_all(db: Database) -> list[Widget]:
    rows = await db.fetchall("SELECT * FROM widgets ORDER BY name")
    return [_row_to_widget(r) for r in rows]


async def update(db: Database, widget_id: str, data: WidgetCreate) -> Widget | None:
    count = await db.execute(
        "UPDATE widgets SET name = ?, description = ?, template = ?, default_w = ?, "
        "default_h = ?, updated_at = ? WHERE id = ?",
        (*_values(data), now(), widget_id),
    )
    return await get(db, widget_id) if count else None


async def delete(db: Database, widget_id: str) -> bool:
    """Raises WidgetInUse if any screen still places it."""
    screens = await placements.screens_using_widget(db, widget_id)
    if screens:
        raise WidgetInUse(widget_id, screens)
    return await db.execute("DELETE FROM widgets WHERE id = ?", (widget_id,)) > 0
