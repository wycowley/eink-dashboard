"""Connections and their secrets. Not journaled: undo never touches credentials."""

from app.db import connections, secrets
from app.db.database import Database
from app.models import Connection, ConnectionCreate
from app.models.connection import normalize_hosts

from .errors import NotFound


async def get(db: Database, connection_id: str) -> Connection:
    connection = await connections.get(db, connection_id)
    if connection is None:
        raise NotFound("connection", connection_id)
    return connection


async def create(db: Database, data: ConnectionCreate) -> Connection:
    return await connections.create(db, data)


async def ensure_api_key(db: Database, provider: str, display_name: str) -> Connection:
    """The provider's connection, created without hosts or secrets if it is new.
    Hosts are only added when the user approves them (`set_secret`)."""
    existing = await connections.get_by_provider(db, provider, "api_key")
    if existing is not None:
        return existing
    return await connections.create(
        db, ConnectionCreate(type="api_key", provider=provider, display_name=display_name)
    )


async def set_secret(
    db: Database,
    connection_id: str,
    name: str,
    value: str | None,
    *,
    add_hosts: list[str] = (),
) -> Connection:
    """Store a secret the user typed and allow the hosts they approved with it.
    `value=None` only approves hosts for a secret already stored."""
    connection = await get(db, connection_id)
    if value is not None:
        await secrets.set(db, connection_id, name, value)
    elif name not in connection.secret_names:
        raise ValueError(f"{name} isn't stored yet, so it needs a value")
    hosts = normalize_hosts([*connection.allowed_hosts, *add_hosts])
    if hosts != connection.allowed_hosts:
        await connections.set_allowed_hosts(db, connection_id, hosts)
    if value is not None and connection.status != "connected":
        await connections.set_status(db, connection_id, "connected")
    return await get(db, connection_id)


async def delete_secret(db: Database, connection_id: str, name: str) -> Connection:
    if not await secrets.delete(db, connection_id, name):
        raise NotFound("secret", name)
    return await get(db, connection_id)


async def delete(db: Database, connection_id: str) -> None:
    """Tools using it are kept, unlinked."""
    if not await connections.delete(db, connection_id):
        raise NotFound("connection", connection_id)
