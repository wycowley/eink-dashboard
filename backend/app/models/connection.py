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
    # Hosts http tools may send this connection's secrets to, e.g. "api.wmata.com".
    allowed_hosts: list[str] = Field(default_factory=list)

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


class SecretRequest(Model):
    """The agent asking the user to type a secret into the web app."""

    id: str
    connection_id: str
    # The connection's display name, e.g. "WMATA (DC Metro)".
    service: str
    secret_name: str
    # Hosts the user approves sending the secret to.
    hosts: list[str]
    # Plain-language steps to get the key.
    instructions: str
    signup_url: str | None = None
    # The secret is already stored: the user may only approve the hosts.
    has_value: bool = False
    # The stored secret was rejected: the user should enter a new one.
    replacing: bool = False


class SecretAnswer(Model):
    # Left out only to approve new hosts for a secret already stored.
    value: str | None = Field(default=None, min_length=1)
