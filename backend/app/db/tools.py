"""Tool definitions of every kind. Builtin rows are seeded by migrations; their code is in tools/builtin/."""

from app.models import Tool, ToolCreate

from .database import Database, from_json, new_id, now, to_json

_COLUMNS = (
    "name, description, kind, namespace_id, input_schema, output_schema, secrets, connection_id, config"
)


def _row_to_tool(row) -> Tool:
    return Tool(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        kind=row["kind"],
        namespace_id=row["namespace_id"],
        input_schema=from_json(row["input_schema"]),
        output_schema=from_json(row["output_schema"]),
        secrets=from_json(row["secrets"]),
        connection_id=row["connection_id"],
        config=from_json(row["config"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _values(data: ToolCreate) -> tuple:
    return (
        data.name,
        data.description,
        data.kind,
        data.namespace_id,
        to_json(data.input_schema),
        to_json(data.output_schema),
        to_json(data.secrets),
        data.connection_id,
        to_json(data.config),
    )


async def create(db: Database, data: ToolCreate) -> Tool:
    tool_id, ts = new_id(), now()
    await db.execute(
        f"INSERT INTO tools (id, {_COLUMNS}, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tool_id, *_values(data), ts, ts),
    )
    return await get(db, tool_id)


async def get(db: Database, tool_id: str) -> Tool | None:
    row = await db.fetchone("SELECT * FROM tools WHERE id = ?", (tool_id,))
    return _row_to_tool(row) if row else None


async def get_by_name(db: Database, name: str) -> Tool | None:
    row = await db.fetchone("SELECT * FROM tools WHERE name = ?", (name,))
    return _row_to_tool(row) if row else None


async def list_all(db: Database) -> list[Tool]:
    rows = await db.fetchall("SELECT * FROM tools ORDER BY name")
    return [_row_to_tool(r) for r in rows]


async def list_by_namespace(db: Database, namespace_id: str) -> list[Tool]:
    rows = await db.fetchall(
        "SELECT * FROM tools WHERE namespace_id = ? ORDER BY name", (namespace_id,)
    )
    return [_row_to_tool(r) for r in rows]


async def update(db: Database, tool_id: str, data: ToolCreate) -> Tool | None:
    count = await db.execute(
        "UPDATE tools SET name = ?, description = ?, kind = ?, namespace_id = ?, "
        "input_schema = ?, output_schema = ?, secrets = ?, connection_id = ?, config = ?, "
        "updated_at = ? "
        "WHERE id = ?",
        (*_values(data), now(), tool_id),
    )
    return await get(db, tool_id) if count else None


async def delete(db: Database, tool_id: str) -> bool:
    return await db.execute("DELETE FROM tools WHERE id = ?", (tool_id,)) > 0


async def set_connection(db: Database, tool_id: str, connection_id: str | None) -> Tool | None:
    """Link a tool to the connection whose secrets it runs with. Allowed for every
    kind, including builtin: it's the user's choice of account, not the tool's definition."""
    count = await db.execute(
        "UPDATE tools SET connection_id = ?, updated_at = ? WHERE id = ?",
        (connection_id, now(), tool_id),
    )
    return await get(db, tool_id) if count else None
