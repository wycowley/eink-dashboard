from datetime import datetime

from app.models import Connection, ConnectionCreate, ConnectionStatus
from app.models.connection import ConnectionType

from .database import Database, from_json, new_id, now, to_json


async def _row_to_connection(db: Database, row) -> Connection:
    names = await db.fetchall(
        "SELECT name FROM secrets WHERE connection_id = ? ORDER BY name", (row["id"],)
    )
    return Connection(
        id=row["id"],
        type=row["type"],
        provider=row["provider"],
        display_name=row["display_name"],
        scopes=from_json(row["scopes"]),
        allowed_hosts=from_json(row["allowed_hosts"]),
        url=row["url"],
        status=row["status"],
        last_ok_at=row["last_ok_at"],
        last_error=row["last_error"],
        expires_at=row["expires_at"],
        secret_names=[r["name"] for r in names],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(db: Database, data: ConnectionCreate) -> Connection:
    connection_id, ts = new_id(), now()
    await db.execute(
        "INSERT INTO connections (id, type, provider, display_name, scopes, allowed_hosts, url, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            connection_id,
            data.type,
            data.provider,
            data.display_name,
            to_json(data.scopes),
            to_json(data.allowed_hosts),
            data.url,
            ts,
            ts,
        ),
    )
    return await get(db, connection_id)


async def get(db: Database, connection_id: str) -> Connection | None:
    row = await db.fetchone("SELECT * FROM connections WHERE id = ?", (connection_id,))
    return await _row_to_connection(db, row) if row else None


async def get_by_provider(
    db: Database, provider: str, type: ConnectionType | None = None
) -> Connection | None:
    """The oldest connection for `provider`, of `type` if given."""
    row = await db.fetchone(
        "SELECT * FROM connections WHERE provider = ? AND (? IS NULL OR type = ?) "
        "ORDER BY created_at LIMIT 1",
        (provider, type, type),
    )
    return await _row_to_connection(db, row) if row else None


async def get_by_url(db: Database, url: str) -> Connection | None:
    row = await db.fetchone(
        "SELECT * FROM connections WHERE url = ? ORDER BY created_at LIMIT 1", (url,)
    )
    return await _row_to_connection(db, row) if row else None


async def set_display_name(db: Database, connection_id: str, display_name: str) -> None:
    await db.execute(
        "UPDATE connections SET display_name = ?, updated_at = ? WHERE id = ?",
        (display_name, now(), connection_id),
    )


async def set_allowed_hosts(db: Database, connection_id: str, hosts: list[str]) -> None:
    await db.execute(
        "UPDATE connections SET allowed_hosts = ?, updated_at = ? WHERE id = ?",
        (to_json(hosts), now(), connection_id),
    )


async def set_grant(
    db: Database, connection_id: str, display_name: str, scopes: list[str], hosts: list[str]
) -> None:
    """What an OAuth sign-in granted."""
    await db.execute(
        "UPDATE connections SET display_name = ?, scopes = ?, allowed_hosts = ?, updated_at = ? "
        "WHERE id = ?",
        (display_name, to_json(scopes), to_json(hosts), now(), connection_id),
    )


async def list_all(db: Database) -> list[Connection]:
    rows = await db.fetchall("SELECT * FROM connections ORDER BY display_name")
    return [await _row_to_connection(db, r) for r in rows]


async def set_status(
    db: Database,
    connection_id: str,
    status: ConnectionStatus,
    *,
    error: str | None = None,
    expires_at: datetime | None = None,
) -> None:
    """A `connected` status also stamps `last_ok_at`."""
    ts = now()
    await db.execute(
        "UPDATE connections SET status = ?, last_error = ?, "
        "last_ok_at = CASE WHEN ? = 'connected' THEN ? ELSE last_ok_at END, "
        "expires_at = COALESCE(?, expires_at), updated_at = ? WHERE id = ?",
        (
            status,
            error,
            status,
            ts,
            expires_at.isoformat() if expires_at else None,
            ts,
            connection_id,
        ),
    )


async def delete(db: Database, connection_id: str) -> bool:
    """Cascades to its secrets."""
    return await db.execute("DELETE FROM connections WHERE id = ?", (connection_id,)) > 0
