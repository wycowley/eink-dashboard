"""Connections own credentials. Secret values have no model; see `db/secrets.py`."""

from datetime import datetime
import re
from typing import Literal

from pydantic import Field, field_validator

from .common import Model, Stored

ConnectionType = Literal["none", "api_key", "secret_url", "oauth", "mcp"]
ConnectionStatus = Literal["connected", "expiring", "needs_reauth", "error"]

HOST_PATTERN = r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$"


class ConnectionCreate(Model):
    type: ConnectionType
    provider: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    scopes: list[str] = Field(default_factory=list)
    # Hosts code tools may send this connection's secrets to, e.g. "api.wmata.com".
    allowed_hosts: list[str] = Field(default_factory=list)
    # An `mcp` connection's server URL.
    url: str | None = None

    @field_validator("allowed_hosts")
    @classmethod
    def _hosts(cls, hosts: list[str]) -> list[str]:
        return normalize_hosts(hosts)


class Connection(ConnectionCreate, Stored):
    status: ConnectionStatus = "connected"
    last_ok_at: datetime | None = None
    last_error: str | None = None
    expires_at: datetime | None = None
    secret_names: list[str] = Field(default_factory=list)


def normalize_hosts(hosts: list[str]) -> list[str]:
    out: list[str] = []
    for host in hosts:
        host = host.strip().lower()
        if not re.match(HOST_PATTERN, host):
            raise ValueError(f"{host!r} is not a host name like api.example.com")
        if host not in out:
            out.append(host)
    return out
