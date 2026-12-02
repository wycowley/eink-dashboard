"""Connecting a remote MCP server: sign in if it asks, then save its tools.

The server is an `mcp` connection (its URL, tokens and client registration). Its tools
go in one namespace, kind `mcp`. Connections aren't journaled; the tools and the
namespace are, so undo removes them and connecting again brings them back.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from mcp.client.auth.exceptions import OAuthFlowError

from app.auth import mcp as mcp_auth
from app.db import connections, namespaces, tools
from app.db.database import Database
from app.models import Connection, ConnectionCreate, McpToolConfig, NamespaceCreate, Tool, ToolCreate
from app.tools import mcp as mcp_client

from . import tools as tool_service
from .errors import ToolInUse
from .journal import Journal

MAX_DESCRIPTION = 1000
TEXT_OUTPUT = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "images": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Images the tool returned, as data: URLs. Only present when there are any.",
        },
    },
}

Outcome = Literal["connected", "needs_sign_in", "cancelled", "timed_out", "declined", "failed"]


class InvalidServerUrl(ValueError):
    pass


@dataclass
class ConnectResult:
    outcome: Outcome
    connection: Connection | None = None
    error: str | None = None
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    # On the server no more, but kept because automations use them.
    kept: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def check_url(url: str) -> str:
    """An https URL (http only on this machine), without credentials or a fragment."""
    parts = urlsplit(url.strip())
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise InvalidServerUrl("an MCP server URL must start with https://")
    if not parts.hostname or parts.username or parts.password or parts.fragment:
        raise InvalidServerUrl("not a plain server URL")
    return parts.geturl()


def host_of(url: str) -> str:
    return urlsplit(url).hostname or url


def _slug(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not slug or not slug[0].isalpha():
        slug = f"{fallback}_{slug}".strip("_")
    return slug[:64]


async def _namespace_for(db: Database, connection: Connection, server: mcp_client.ServerTools, journal: Journal | None) -> str:
    """This server's namespace: the one its tools are in, or a new one."""
    for tool in await tools.list_all(db):
        if tool.connection_id == connection.id and tool.kind == "mcp":
            return tool.namespace_id
    base = _slug(server.name or host_of(connection.url or ""), "mcp")[:48]
    name, n = base, 2
    while await namespaces.get_by_name(db, name) is not None:
        name, n = f"{base}_{n}", n + 1
    description = (server.instructions or f"Tools from the {connection.display_name} MCP server.")[:MAX_DESCRIPTION]
    namespace = await tool_service.create_namespace(
        db, NamespaceCreate(name=name, description=description), journal=journal
    )
    return namespace.id


def _definition(remote: Any, name: str, namespace_id: str, connection_id: str) -> ToolCreate:
    annotations = remote.annotations
    return ToolCreate(
        name=name,
        description=(remote.description or remote.title or remote.name)[:MAX_DESCRIPTION],
        kind="mcp",
        namespace_id=namespace_id,
        input_schema=remote.input_schema or {"type": "object", "properties": {}},
        output_schema=remote.output_schema or TEXT_OUTPUT,
        connection_id=connection_id,
        config=McpToolConfig(
            remote_name=remote.name,
            read_only=bool(annotations and annotations.read_only_hint),
        ).model_dump(),
    )


def _tool_name(namespace: str, remote: str) -> str:
    """`<namespace>_<remote name>`, unless the server already starts its names that way
    (Lucid's `lucid_search`)."""
    slug = _slug(remote, "mcp")
    return slug if slug.startswith(f"{namespace}_") else _slug(f"{namespace}_{remote}", "mcp")


async def _free_name(db: Database, name: str) -> str:
    base, n = name, 2
    while await tools.get_by_name(db, name) is not None:
        name, n = f"{base[:60]}_{n}", n + 1
    return name


async def _in_use(db: Database, name: str) -> bool:
    try:
        await tool_service.check_tool_unused(db, name)
    except ToolInUse:
        return True
    return False


async def _sync_tools(
    db: Database,
    connection: Connection,
    server: mcp_client.ServerTools,
    namespace_id: str,
    result: ConnectResult,
    journal: Journal | None,
) -> None:
    namespace = await tool_service.get_namespace(db, namespace_id)
    mine: dict[str, Tool] = {
        t.config["remote_name"]: t
        for t in await tools.list_all(db)
        if t.kind == "mcp" and t.connection_id == connection.id
    }
    for remote in server.tools:
        existing = mine.pop(remote.name, None)
        name = _tool_name(namespace.name, remote.name)
        if existing is None:
            name = await _free_name(db, name)
            await tool_service.create(db, _definition(remote, name, namespace_id, connection.id), journal=journal)
            result.added.append(name)
            continue
        # Renamed only when the name is free and no automation calls the old one.
        if name != existing.name and (
            await tools.get_by_name(db, name) is not None or await _in_use(db, existing.name)
        ):
            name = existing.name
        wanted = _definition(remote, name, existing.namespace_id, connection.id)
        if wanted.model_dump() != existing.model_dump(include=set(ToolCreate.model_fields)):
            await tool_service.update(db, existing.id, wanted, journal=journal)
            result.updated.append(name)
    for gone in mine.values():
        try:
            await tool_service.delete(db, gone.id, journal=journal)
            result.removed.append(gone.name)
        except ToolInUse:
            result.kept.append(gone.name)


async def connect(
    db: Database,
    url: str,
    *,
    sign_in: mcp_auth.SignIn | None = None,
    redirect_uri: str | None = None,
    journal: Journal | None = None,
    fresh_sign_in: bool = False,
) -> ConnectResult:
    """Connect (or reconnect) the server at `url` and sync its tools. Never raises for
    a server that fails; the outcome says what happened. `fresh_sign_in` signs in again
    even if the stored sign-in still works."""
    url = check_url(url)
    host = host_of(url)
    connection = await connections.get_by_url(db, url)
    if connection is None:
        connection = await connections.create(
            db,
            ConnectionCreate(type="mcp", provider=host, display_name=host, allowed_hosts=[host], url=url),
        )
    auth = await mcp_auth.provider(
        db, connection.id, url, redirect_uri=redirect_uri, sign_in=sign_in, fresh=fresh_sign_in
    )
    try:
        server = await mcp_client.list_tools(url, auth)
    except BaseException as exc:
        inner = mcp_client.unwrap(exc)
        if not isinstance(inner, Exception):
            raise
        result = await _failed(db, connection, inner)
        result.connection = await connections.get(db, connection.id)
        return result

    display_name = server.title or server.name or host
    if display_name != connection.display_name:
        await connections.set_display_name(db, connection.id, display_name)
    await connections.set_status(db, connection.id, "connected")
    connection = await connections.get(db, connection.id)
    result = ConnectResult("connected", connection)
    namespace_id = await _namespace_for(db, connection, server, journal)
    await _sync_tools(db, connection, server, namespace_id, result, journal)
    return result


async def _failed(db: Database, connection: Connection, exc: Exception) -> ConnectResult:
    if isinstance(exc, mcp_auth.SignInNeeded):
        await connections.set_status(db, connection.id, "needs_reauth", error="needs a sign-in")
        return ConnectResult("needs_sign_in", connection, "the server needs you to sign in")
    if isinstance(exc, mcp_auth.SignInStopped):
        return ConnectResult(exc.result, connection)  # type: ignore[arg-type]
    if isinstance(exc, mcp_auth.SignInRefused):
        return ConnectResult("declined", connection, str(exc))
    message = f"{type(exc).__name__}: {exc}"[:500]
    if isinstance(exc, OAuthFlowError):
        message = f"sign-in setup failed: {exc}"[:500]
    await connections.set_status(db, connection.id, "error", error=message[:300])
    return ConnectResult("failed", connection, message)
