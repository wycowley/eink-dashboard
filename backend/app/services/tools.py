"""Tools and namespaces. Builtin tools are defined in code: only their connection can change."""

from typing import Any
from urllib.parse import urlsplit

from app.auth import oauth
from app.db import automations, connections, namespaces, tools
from app.db.database import Database
from app.models import CodeToolConfig, Connection, HttpToolConfig, Namespace, NamespaceCreate, Tool, ToolCreate
from app.models.common import Model
from app.tools import http

from .errors import BuiltinTool, InvalidTool, NotFound, ToolInUse
from .journal import Journal, record


class ToolPatch(Model):
    """Only the fields to change."""

    name: str | None = None
    description: str | None = None
    namespace_id: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    secrets: list[str] | None = None
    connection_id: str | None = None
    config: dict[str, Any] | None = None


# --- namespaces ----------------------------------------------------------------


async def get_namespace(db: Database, namespace_id: str) -> Namespace:
    namespace = await namespaces.get(db, namespace_id)
    if namespace is None:
        raise NotFound("namespace", namespace_id)
    return namespace


async def create_namespace(
    db: Database, data: NamespaceCreate, *, journal: Journal | None = None
) -> Namespace:
    namespace = await namespaces.create(db, data)
    await record(journal, "namespace", namespace.id, None, namespace)
    return namespace


async def update_namespace(
    db: Database, namespace_id: str, data: NamespaceCreate, *, journal: Journal | None = None
) -> Namespace:
    before = await get_namespace(db, namespace_id)
    namespace = await namespaces.update(db, namespace_id, data)
    await record(journal, "namespace", namespace_id, before, namespace)
    return namespace


async def delete_namespace(
    db: Database, namespace_id: str, *, journal: Journal | None = None
) -> None:
    """Raises `NamespaceInUse` if it still has tools."""
    before = await get_namespace(db, namespace_id)
    await namespaces.delete(db, namespace_id)
    await record(journal, "namespace", namespace_id, before, None)


# --- tools ---------------------------------------------------------------------


async def get(db: Database, tool_id: str) -> Tool:
    tool = await tools.get(db, tool_id)
    if tool is None:
        raise NotFound("tool", tool_id)
    return tool


async def get_by_name(db: Database, name: str) -> Tool:
    tool = await tools.get_by_name(db, name)
    if tool is None:
        raise NotFound("tool", name)
    return tool


async def check(db: Database, data: ToolCreate) -> None:
    """References exist and an http or code definition is complete and consistent."""
    if await namespaces.get(db, data.namespace_id) is None:
        raise InvalidTool(f"namespace {data.namespace_id} doesn't exist")
    await check_definition(db, data)


async def check_definition(db: Database, data: ToolCreate) -> None:
    """Everything but the namespace, which a draft may not have yet."""
    connection = None
    if data.connection_id:
        connection = await connections.get(db, data.connection_id)
        if connection is None:
            raise InvalidTool(f"connection {data.connection_id} doesn't exist")
    if data.secrets and connection is None:
        raise InvalidTool("a tool with secrets needs a connection_id")
    if data.kind == "mcp" and (connection is None or connection.type != "mcp" or not connection.url):
        raise InvalidTool("an mcp tool needs the connection of its MCP server")
    if data.kind == "code":
        _check_code(data, connection)
    if data.kind != "http":
        return

    config = HttpToolConfig.model_validate(data.config)
    used_inputs, used_secrets = http.placeholders(config.model_dump())
    declared = set((data.input_schema.get("properties") or {}).keys())
    if unknown := sorted(used_inputs - declared):
        raise InvalidTool(f"placeholders {unknown} aren't properties of input_schema")
    if undeclared := sorted(used_secrets - set(data.secrets)):
        raise InvalidTool(f"secret placeholders {undeclared} aren't listed in `secrets`")
    if unused := sorted(set(data.secrets) - used_secrets):
        raise InvalidTool(f"secrets {unused} are listed but never used in the request")
    if data.secrets and connection.type == "oauth" and data.secrets != [oauth.ACCESS_TOKEN]:
        raise InvalidTool(f"a sign-in connection only provides the secret {oauth.ACCESS_TOKEN!r}")
    if data.secrets:
        if "{" in urlsplit(config.url).netloc:
            raise InvalidTool("a tool that sends secrets can't have placeholders in the URL's host")
        host = http.host_of(config.url)
        if host not in connection.allowed_hosts:
            allowed = ", ".join(connection.allowed_hosts) or "none yet"
            if connection.type == "oauth":
                raise InvalidTool(
                    f"{connection.display_name}'s sign-in may only be sent to: {allowed}; not to {host}"
                )
            raise InvalidTool(
                f"{connection.display_name}'s key may only be sent to: {allowed}; "
                f"not to {host}. Ask the user for the key again with this host."
            )


def _check_code(data: ToolCreate, connection: Connection | None) -> None:
    config = CodeToolConfig.model_validate(data.config)
    if connection is None or not data.secrets:
        return
    if connection.type == "oauth" and data.secrets != [oauth.ACCESS_TOKEN]:
        raise InvalidTool(f"a sign-in connection only provides the secret {oauth.ACCESS_TOKEN!r}")
    if not set(config.hosts) & set(connection.allowed_hosts):
        allowed = ", ".join(connection.allowed_hosts) or "none yet"
        raise InvalidTool(
            f"{connection.display_name}'s secrets may only be sent to: {allowed}. None of the tool's hosts is one."
        )


async def create(
    db: Database, data: ToolCreate, *, tool_id: str | None = None, journal: Journal | None = None
) -> Tool:
    """`tool_id`: the id a code tool was approved under."""
    await check(db, data)
    tool = await tools.create(db, data, tool_id=tool_id)
    await record(journal, "tool", tool.id, None, tool)
    return tool


async def check_update(db: Database, before: Tool, data: ToolCreate) -> None:
    if before.kind == "builtin":
        raise BuiltinTool("edited")
    await check(db, data)
    if data.name != before.name:
        await check_tool_unused(db, before.name)


async def update(
    db: Database, tool_id: str, data: ToolCreate, *, journal: Journal | None = None
) -> Tool:
    before = await get(db, tool_id)
    await check_update(db, before, data)
    tool = await tools.update(db, tool_id, data)
    await record(journal, "tool", tool_id, before, tool)
    return tool


async def patch(
    db: Database, tool_id: str, changes: ToolPatch, *, journal: Journal | None = None
) -> Tool:
    return await update(db, tool_id, patched(await get(db, tool_id), changes), journal=journal)


def patched(current: Tool, changes: ToolPatch) -> ToolCreate:
    fields = current.model_dump(include=set(ToolCreate.model_fields))
    fields.update(changes.model_dump(exclude_unset=True))
    return ToolCreate.model_validate(fields)


async def check_tool_unused(db: Database, name: str) -> None:
    users = [a.name for a in await automations.list_all(db) if a.tool == name]
    if users:
        raise ToolInUse(name, users)


async def delete(db: Database, tool_id: str, *, journal: Journal | None = None) -> None:
    """Raises `ToolInUse` while an automation calls it."""
    before = await get(db, tool_id)
    if before.kind == "builtin":
        raise BuiltinTool("deleted")
    await check_tool_unused(db, before.name)
    await tools.delete(db, tool_id)
    await record(journal, "tool", tool_id, before, None)


async def set_connection(db: Database, tool_id: str, connection_id: str | None) -> Tool:
    """Allowed for builtins too."""
    await get(db, tool_id)
    if connection_id and not await connections.get(db, connection_id):
        raise InvalidTool(f"connection {connection_id} doesn't exist")
    return await tools.set_connection(db, tool_id, connection_id)
