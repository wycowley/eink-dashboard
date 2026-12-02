"""Connections and their secrets. Secrets are write-only: no route returns a value."""

from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.db import connections, secrets
from app.models import Connection, ConnectionCreate
from app.models.common import Model
from app.services import connections as service
from app.services import sign_in

from .deps import DB, AppSettings, ConnectionSignIns

router = APIRouter(prefix="/connections", tags=["connections"])


class SecretValue(Model):
    value: str = Field(min_length=1)


class SignInStart(Model):
    # The web app's own address, where the relay sends the browser back.
    origin: str = Field(min_length=1)


class SignInStatus(Model):
    status: Literal["none", "signing_in", "connected", "declined", "timed_out", "failed"]
    url: str | None = None
    error: str | None = None


def _status(attempt: sign_in.Attempt | None) -> SignInStatus:
    if attempt is None:
        return SignInStatus(status="none")
    return SignInStatus(status=attempt.status, url=attempt.url, error=attempt.error)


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


@router.post("/{connection_id}/sign-in")
async def start_sign_in(
    db: DB, settings: AppSettings, sign_ins: ConnectionSignIns, connection_id: str, body: SignInStart
) -> SignInStatus:
    """Reconnect an OAuth or MCP connection. `url` is the provider's page to open,
    unless it reconnected without one; poll GET for the outcome."""
    try:
        attempt = await sign_ins.start(
            connection_id, relay_url=settings.oauth_relay_url, origin=body.origin
        )
    except sign_in.CannotSignIn as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return _status(attempt)


@router.get("/{connection_id}/sign-in")
async def get_sign_in(sign_ins: ConnectionSignIns, connection_id: str) -> SignInStatus:
    return _status(sign_ins.get(connection_id))
