"""Connections and their secrets.

Secrets are **write-only** over the API: the frontend can set, replace or delete
them, and sees only their names (`Connection.secret_names`). No route ever
returns a secret value.

Health fields (`status`, `last_ok_at`, `last_error`, `expires_at`) are written by
auth/, not here. OAuth and MCP connections will be created through auth/'s
sign-in flow; this router covers the manual kinds (api_key, secret_url, none).
"""

from fastapi import APIRouter, status
from pydantic import Field

from app.db import connections, secrets
from app.models import Connection, ConnectionCreate
from app.models.common import Model

from .deps import DB
from .errors import found

router = APIRouter(prefix="/connections", tags=["connections"])


class SecretValue(Model):
    value: str = Field(min_length=1)


# --- connections ---------------------------------------------------------------


@router.get("")
async def list_connections(db: DB) -> list[Connection]:
    return await connections.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connection(db: DB, data: ConnectionCreate) -> Connection:
    return await connections.create(db, data)


@router.get("/{connection_id}")
async def get_connection(db: DB, connection_id: str) -> Connection:
    return found(await connections.get(db, connection_id), "connection", connection_id)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(db: DB, connection_id: str) -> None:
    """Deletes the connection and its secrets. Tools using it are kept, unlinked."""
    found(await connections.delete(db, connection_id), "connection", connection_id)


# --- secrets (write-only) ------------------------------------------------------


@router.put("/{connection_id}/secrets")
async def replace_secrets(db: DB, connection_id: str, values: dict[str, str]) -> Connection:
    """Replace all of a connection's secrets at once (e.g. re-entering an API key)."""
    found(await connections.get(db, connection_id), "connection", connection_id)
    await secrets.set_many(db, connection_id, values)
    return await connections.get(db, connection_id)


@router.put("/{connection_id}/secrets/{name}")
async def set_secret(db: DB, connection_id: str, name: str, body: SecretValue) -> Connection:
    found(await connections.get(db, connection_id), "connection", connection_id)
    await secrets.set(db, connection_id, name, body.value)
    return await connections.get(db, connection_id)


@router.delete("/{connection_id}/secrets/{name}")
async def delete_secret(db: DB, connection_id: str, name: str) -> Connection:
    found(await secrets.delete(db, connection_id, name), "secret", name)
    return await connections.get(db, connection_id)
