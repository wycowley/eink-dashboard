from app.models import Namespace, NamespaceCreate

from .database import Database, new_id, now


class NamespaceInUse(Exception):
    def __init__(self, namespace_id: str, tool_names: list[str]):
        self.namespace_id = namespace_id
        self.tool_names = tool_names
        super().__init__(f"namespace {namespace_id} still has tools: {', '.join(tool_names)}")


def _row_to_namespace(row) -> Namespace:
    return Namespace(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(db: Database, data: NamespaceCreate) -> Namespace:
    namespace_id, ts = new_id(), now()
    await db.execute(
        "INSERT INTO namespaces (id, name, description, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (namespace_id, data.name, data.description, ts, ts),
    )
    return await get(db, namespace_id)


async def get(db: Database, namespace_id: str) -> Namespace | None:
    row = await db.fetchone("SELECT * FROM namespaces WHERE id = ?", (namespace_id,))
    return _row_to_namespace(row) if row else None


async def get_by_name(db: Database, name: str) -> Namespace | None:
    row = await db.fetchone("SELECT * FROM namespaces WHERE name = ?", (name,))
    return _row_to_namespace(row) if row else None


async def list_all(db: Database) -> list[Namespace]:
    rows = await db.fetchall("SELECT * FROM namespaces ORDER BY name")
    return [_row_to_namespace(r) for r in rows]


async def update(db: Database, namespace_id: str, data: NamespaceCreate) -> Namespace | None:
    count = await db.execute(
        "UPDATE namespaces SET name = ?, description = ?, updated_at = ? WHERE id = ?",
        (data.name, data.description, now(), namespace_id),
    )
    return await get(db, namespace_id) if count else None


async def delete(db: Database, namespace_id: str) -> bool:
    """Raises NamespaceInUse if any tool still belongs to it."""
    rows = await db.fetchall(
        "SELECT name FROM tools WHERE namespace_id = ? ORDER BY name", (namespace_id,)
    )
    if rows:
        raise NamespaceInUse(namespace_id, [r["name"] for r in rows])
    return await db.execute("DELETE FROM namespaces WHERE id = ?", (namespace_id,)) > 0


async def restore(db: Database, namespace: Namespace) -> None:
    """Put a namespace back with its original id, for undo."""
    await db.execute(
        "INSERT INTO namespaces (id, name, description, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
        "description = excluded.description, updated_at = excluded.updated_at",
        (namespace.id, namespace.name, namespace.description, namespace.created_at.isoformat(), now()),
    )
