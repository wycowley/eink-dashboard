"""Connections and their secrets. Secrets are write-only: no route returns a value."""

from fastapi import APIRouter, status
from pydantic import Field

from app.db import connections, secrets
from app.models import Connection, ConnectionCreate
from app.models.common import Model
from app.services import connections as service

from .deps import DB

router = APIRouter(prefix="/connections", tags=["connections"])


class SecretValue(Model):
    value: str = Field(min_length=1)


@router.get("")
async def list_connections(db: DB) -> list[Connection]:
    return await connections.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connection(db: DB, data: ConnectionCreate) -> Connection:
    return await service.create(db, data)


@router.get("/{connection_id}")
async def get_connection(db: DB, connection_id: str) -> Connection:
    return await service.get(db, connection_id)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(db: DB, connection_id: str) -> None:
    """Tools using it are kept, unlinked."""
    await service.delete(db, connection_id)


@router.put("/{connection_id}/secrets")
async def replace_secrets(db: DB, connection_id: str, values: dict[str, str]) -> Connection:
    """Replace all of a connection's secrets at once."""
    await service.get(db, connection_id)
    await secrets.set_many(db, connection_id, values)
    return await service.get(db, connection_id)


@router.put("/{connection_id}/secrets/{name}")
async def set_secret(db: DB, connection_id: str, name: str, body: SecretValue) -> Connection:
    return await service.set_secret(db, connection_id, name, body.value)


@router.delete("/{connection_id}/secrets/{name}")
async def delete_secret(db: DB, connection_id: str, name: str) -> Connection:
    return await service.delete_secret(db, connection_id, name)
