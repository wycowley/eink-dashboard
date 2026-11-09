"""Connections own credentials. Secret values have no model; see `db/secrets.py`."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from .common import Model, Stored

ConnectionType = Literal["none", "api_key", "secret_url", "oauth", "mcp"]
ConnectionStatus = Literal["connected", "expiring", "needs_reauth", "error"]


class ConnectionCreate(Model):
    type: ConnectionType
    provider: str
    display_name: str
    scopes: list[str] = Field(default_factory=list)


class Connection(ConnectionCreate, Stored):
    status: ConnectionStatus = "connected"
    last_ok_at: datetime | None = None
    last_error: str | None = None
    expires_at: datetime | None = None
    secret_names: list[str] = Field(default_factory=list)
