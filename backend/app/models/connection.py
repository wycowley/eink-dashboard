"""Connections own credentials. Tools reference a connection_id, never raw secrets.

Secret *values* deliberately have no model here: they only travel from `db.secrets`
to the caller that passes them into a tool's `run()`.
"""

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
    # Names (not values) of the secrets stored for this connection.
    secret_names: list[str] = Field(default_factory=list)
