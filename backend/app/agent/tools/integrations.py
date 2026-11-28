"""Tools of the `integrations` skill: the user's services, their tools and keys.
No tool here reads or returns a secret value."""

import json
from typing import Any

from pydantic import Field

from app.db import connections, namespaces, tools
from app.db.database import new_id
from app.models import HttpToolConfig, NamespaceCreate, SecretRequest, ToolCreate
from app.models.common import Model
from app.models.connection import normalize_hosts
from app.models.namespace import NAME_PATTERN
from app.runtime.executor import ToolError, call_tool, try_http
from app.services import connections as connection_service
from app.services import tools as service
from app.services.tools import ToolPatch
from app.tools.http import infer_schema, pick

from .base import AgentTool, ToolContext
from .mcp import CONNECT_MCP_SERVER
from .oauth import START_OAUTH, describe as describe_sign_ins
from .read import NoInput
from .undo import UNDO_CHANGES

PREVIEW_CHARS = 6_000


def _preview(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + " [truncated]"


class NameInput(Model):
    name: str = Field(description="The tool's name.")


class RequestApiKeyInput(Model):
    service: str = Field(description='What the user calls it, e.g. "WMATA (DC Metro)".')
    provider: str = Field(
        pattern=NAME_PATTERN, description='Short id for the service, e.g. "wmata".'
    )
    secret_name: str = Field(
        pattern=NAME_PATTERN, description='Service and kind of credential, e.g. "wmata_api_key".'
    )
    hosts: list[str] = Field(
        min_length=1,
        description='Every host the key will be sent to, e.g. ["api.wmata.com"]. The key is '
        "never sent anywhere else.",
    )
    instructions: str = Field(
        description="Short, plain steps for getting the key: where to sign up, which button "
        "to press, what the key looks like. Shown next to the input."
    )
    signup_url: str | None = Field(default=None, description="Where to get the key.")
    replace: bool = Field(
        default=False, description="Ask even if a key is stored, e.g. after it was rejected."
    )


class TryRequestInput(HttpToolConfig):
    inputs: dict[str, Any] = Field(
        default_factory=dict, description="Values for the `{name}` placeholders."
    )
    connection_id: str | None = Field(
        default=None, description="The connection whose secrets fill `{secret:name}`."
    )
    secrets: list[str] = Field(
        default_factory=list, description="The secret names the request uses."
    )


class CreateHttpToolInput(Model):
    name: str = Field(pattern=NAME_PATTERN, description='e.g. "wmata_next_trains".')
    description: str = Field(
        description="What it does and when to use it, for search. One or two sentences."
    )
    namespace: str = Field(
        pattern=NAME_PATTERN, description='The service it belongs to, e.g. "wmata".'
    )
    namespace_description: str | None = Field(
        default=None,
        description="Required when the namespace is new: one sentence about the service.",
    )
    input_schema: dict[str, Any] = Field(
        description="JSON Schema object; one property per `{name}` placeholder, each with a "
        "description, and `default` where there is a sensible one."
    )
    output_schema: dict[str, Any] = Field(
        default_factory=dict,
        description="The output_schema try_http_request returned, with descriptions added.",
    )
    connection_id: str | None = None
    secrets: list[str] = Field(default_factory=list)
    config: HttpToolConfig


class UpdateToolInput(Model):
    name: str
    changes: ToolPatch = Field(description="Only the fields to change.")


class TestToolInput(Model):
    name: str
    inputs: dict[str, Any] = Field(default_factory=dict)


def _one_or_list(values: list[Any]) -> Any:
    unique = sorted({v for v in values if v is not None})
    return unique[0] if len(unique) == 1 else unique or None


def _describe_service(ns: Any, ns_tools: list[Any], connection_names: dict[str, str]) -> dict[str, Any]:
    out = {
        "namespace": ns.name,
        "description": ns.description,
        "kind": _one_or_list([t.kind for t in ns_tools]),
        "connection": _one_or_list([connection_names.get(t.connection_id) for t in ns_tools]),
        "tool_count": len(ns_tools),
    }
    # MCP tools are found with tool_search; listing them all would flood the context.
    if any(t.kind != "mcp" for t in ns_tools):
        out["tools"] = [t.name for t in ns_tools]
    return out


async def _list_integrations(ctx: ToolContext, data: NoInput) -> dict[str, Any]:
    all_tools = await tools.list_all(ctx.db)
    all_connections = await connections.list_all(ctx.db)
    by_id = {c.id: c.display_name for c in all_connections}
    return {
        "services": [
            _describe_service(ns, [t for t in all_tools if t.namespace_id == ns.id], by_id)
            for ns in await namespaces.list_all(ctx.db)
        ],
        "connections": [
            c.model_dump(
                mode="json",
                include={
                    "id", "provider", "display_name", "type", "status", "last_error",
                    "last_ok_at", "secret_names", "allowed_hosts", "url", "scopes",
                },
            )
            for c in all_connections
        ],
        "sign_in_providers": describe_sign_ins(),
    }


async def _get_tool(ctx: ToolContext, data: NameInput) -> dict[str, Any]:
    return (await service.get_by_name(ctx.db, data.name)).model_dump(mode="json")


async def _request_api_key(ctx: ToolContext, data: RequestApiKeyInput) -> dict[str, Any]:
    if ctx.ask_user is None:
        raise RuntimeError("can't ask the user for a key here")
    hosts = normalize_hosts(data.hosts)
    connection = await connection_service.ensure_api_key(ctx.db, data.provider, data.service)
    stored = data.secret_name in connection.secret_names
    covered = set(hosts) <= set(connection.allowed_hosts)
    replacing = stored and (data.replace or connection.status == "needs_reauth")
    if stored and covered and not replacing:
        result = "already_set"
    else:
        result = await ctx.ask_user(
            SecretRequest(
                id=new_id(),
                connection_id=connection.id,
                service=connection.display_name,
                secret_name=data.secret_name,
                hosts=hosts,
                instructions=data.instructions,
                signup_url=data.signup_url,
                # Only approving hosts: a value is optional.
                has_value=stored and not replacing,
                replacing=replacing,
            )
        )
    connection = await connection_service.get(ctx.db, connection.id)
    return {
        "result": result,
        "connection_id": connection.id,
        "secret_names": connection.secret_names,
        "allowed_hosts": connection.allowed_hosts,
    }


async def _try_request(ctx: ToolContext, data: TryRequestInput) -> dict[str, Any]:
    config = HttpToolConfig.model_validate(data.model_dump(include=set(HttpToolConfig.model_fields)))
    try:
        response = await try_http(
            ctx.db,
            config,
            data.inputs,
            connection_id=data.connection_id,
            secret_names=data.secrets,
        )
    except ToolError as exc:
        return {"ok": False, "error": str(exc)}
    result: dict[str, Any] = {"status": response.status, "ok": 200 <= response.status < 300}
    if not result["ok"]:
        result["body"] = _preview(response.body)
        return result
    try:
        picked = pick(response.body, config.response_path)
    except Exception as exc:
        result["error"] = str(exc)
        if isinstance(response.body, dict):
            result["top_level_keys"] = list(response.body)[:50]
        return result
    result["body"] = _preview(picked)
    result["output_schema"] = infer_schema(picked)
    return result


async def _create_http_tool(ctx: ToolContext, data: CreateHttpToolInput) -> dict[str, Any]:
    namespace = await namespaces.get_by_name(ctx.db, data.namespace)
    if namespace is None:
        if not data.namespace_description:
            raise ValueError(f"namespace {data.namespace!r} is new: give namespace_description")
        namespace = await service.create_namespace(
            ctx.db,
            NamespaceCreate(name=data.namespace, description=data.namespace_description),
            journal=ctx.journal,
        )
    tool = await service.create(
        ctx.db,
        ToolCreate(
            name=data.name,
            description=data.description,
            kind="http",
            namespace_id=namespace.id,
            input_schema=data.input_schema,
            output_schema=data.output_schema,
            secrets=data.secrets,
            connection_id=data.connection_id,
            config=data.config.model_dump(),
        ),
        journal=ctx.journal,
    )
    return tool.model_dump(mode="json")


async def _update_tool(ctx: ToolContext, data: UpdateToolInput) -> dict[str, Any]:
    tool = await service.get_by_name(ctx.db, data.name)
    updated = await service.patch(ctx.db, tool.id, data.changes, journal=ctx.journal)
    return updated.model_dump(mode="json")


async def _delete_tool(ctx: ToolContext, data: NameInput) -> str:
    tool = await service.get_by_name(ctx.db, data.name)
    await service.delete(ctx.db, tool.id, journal=ctx.journal)
    remaining = await tools.list_by_namespace(ctx.db, tool.namespace_id)
    if not remaining:
        await service.delete_namespace(ctx.db, tool.namespace_id, journal=ctx.journal)
        return "deleted, along with its now-empty namespace"
    return "deleted"


async def _test_tool(ctx: ToolContext, data: TestToolInput) -> dict[str, Any]:
    await service.get_by_name(ctx.db, data.name)
    try:
        output = await call_tool(ctx.db, data.name, data.inputs)
    except ToolError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "output": _preview(output)}


INTEGRATION_TOOLS = [
    AgentTool(
        name="list_integrations",
        description=(
            "List the user's services: each namespace with its kind, connection and tool "
            "count (tool names too, except for MCP servers, whose tools you find with "
            "tool_search), every connection (status, which secrets are stored, hosts its keys may go to), and "
            "the providers the user can sign in to with start_oauth. Never shows secret values."
        ),
        input_model=NoInput,
        handler=_list_integrations,
    ),
    AgentTool(
        name="get_tool",
        description="One tool's full definition: schemas, request config, connection.",
        input_model=NameInput,
        handler=_get_tool,
    ),
    AgentTool(
        name="request_api_key",
        description=(
            "Ask the user to paste an API key into a secure box in the chat, and wait for "
            "them. Creates the service's connection if needed. You never see the key. "
            "Returns result: saved, approved (hosts only), already_set, cancelled or "
            "timed_out, plus the connection_id to use."
        ),
        input_model=RequestApiKeyInput,
        handler=_request_api_key,
    ),
    AgentTool(
        name="try_http_request",
        description=(
            "Send a draft request without saving anything. `{name}` placeholders are filled "
            "from `inputs`, `{secret:name}` from the connection. Returns the status, the "
            "body (after response_path) and an inferred output_schema."
        ),
        input_model=TryRequestInput,
        handler=_try_request,
    ),
    AgentTool(
        name="create_http_tool",
        description=(
            "Save a working request as a tool the user's automations and chats can use. "
            "Creates its namespace if new."
        ),
        input_model=CreateHttpToolInput,
        handler=_create_http_tool,
    ),
    AgentTool(
        name="update_tool",
        description="Change an http tool. Only the fields given change.",
        input_model=UpdateToolInput,
        handler=_update_tool,
    ),
    AgentTool(
        name="delete_tool",
        description="Delete an http tool. Refused while an automation uses it.",
        input_model=NameInput,
        handler=_delete_tool,
    ),
    AgentTool(
        name="test_tool",
        description="Run a saved tool once with these inputs and return its output.",
        input_model=TestToolInput,
        handler=_test_tool,
    ),
    START_OAUTH,
    CONNECT_MCP_SERVER,
    UNDO_CHANGES,
]
