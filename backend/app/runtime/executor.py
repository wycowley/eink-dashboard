"""Runs automations: resolve `$state`/`$now` inputs, call the tool, write the output to state."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx2

from app.auth import mcp as mcp_auth
from app.auth import oauth, providers
from app.db import automations, connections, secrets, state, tools
from app.db.database import Database
from app.llm.usage import Caller, calling_as
from app.models import Automation, Connection, HttpToolConfig, McpToolConfig, Tool
from app.models.automation import RunStatus, now_ref, state_ref
from app.tools import base  # importing registers the builtins
from app.tools import http
from app.tools import mcp as mcp_client

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0


class ToolError(Exception):
    """A tool couldn't run or failed. The message has secrets scrubbed out."""


def source_for(automation_id: str) -> str:
    return f"automation:{automation_id}"


async def _signed_in_connection(db: Database, sign_in: base.SignIn) -> Connection:
    provider = providers.get(sign_in.provider)
    if provider is None:
        raise ToolError(f"this dashboard has no {sign_in.provider} sign-in")
    connection = await connections.get_by_provider(db, provider.id, "oauth")
    if connection is None:
        raise ToolError(f"not signed in to {provider.name} yet. Sign in with {sign_in.access} access first.")
    if sign_in.access not in provider.access_granted(connection.scopes):
        raise ToolError(
            f"{connection.display_name} hasn't allowed {sign_in.access} access. Sign in again and allow it."
        )
    return connection


async def _connection(db: Database, tool: Tool) -> Connection | None:
    if tool.kind == "builtin" and not tool.connection_id and (sign_in := base.sign_in(tool.name)):
        return await _signed_in_connection(db, sign_in)
    if not tool.secrets and tool.kind != "mcp":
        return None
    if not tool.connection_id:
        raise ToolError(
            f"tool {tool.name!r} needs secrets {tool.secrets} but has no connection"
        )
    connection = await connections.get(db, tool.connection_id)
    if connection is None:
        raise ToolError(f"tool {tool.name!r} is linked to a connection that no longer exists")
    return connection


async def _oauth_secrets(db: Database, tool: Tool, connection: Connection) -> dict[str, str]:
    provider = providers.get(connection.provider)
    if provider is None:
        raise ToolError(f"{connection.display_name} uses a sign-in this dashboard no longer has")
    if other := [n for n in tool.secrets if n != oauth.ACCESS_TOKEN]:
        raise ToolError(f"a {provider.name} sign-in only provides {oauth.ACCESS_TOKEN}, not {other}")
    try:
        token = await oauth.access_token(db, connection, provider)
    except oauth.ReauthNeeded:
        raise ToolError(
            f"{connection.display_name} needs you to sign in again. Reconnect it on the Connections page."
        ) from None
    except (oauth.OAuthError, oauth.NotConfigured, httpx2.HTTPError) as exc:
        await connections.set_status(db, connection.id, "error", error=f"refresh failed: {exc}"[:300])
        raise ToolError(f"couldn't refresh the {provider.name} sign-in: {type(exc).__name__}") from None
    return {oauth.ACCESS_TOKEN: token}


async def _load_secrets(db: Database, tool: Tool, connection: Connection | None) -> dict[str, str]:
    if connection is None:
        return {}
    if connection.type == "oauth":
        return await _oauth_secrets(db, tool, connection)
    stored = await secrets.get_for_connection(db, connection.id)
    missing = [name for name in tool.secrets if name not in stored]
    if missing:
        raise ToolError(
            f"{connection.display_name} isn't set up yet: missing {', '.join(missing)}. "
            "Add it on the Connections page."
        )
    return {name: stored[name] for name in tool.secrets}


def _scrub(message: str, values: dict[str, str]) -> str:
    for value in values.values():
        if value:
            message = message.replace(value, "***")
    return message


def _scrub_value(value: Any, values: dict[str, str]) -> Any:
    """An API that echoes the key back mustn't put it in state or a prompt."""
    if not values:
        return value
    if isinstance(value, str):
        return _scrub(value, values)
    if isinstance(value, dict):
        return {_scrub(k, values): _scrub_value(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_value(v, values) for v in value]
    return value


def _status_code(exc: Exception) -> int | None:
    if isinstance(exc, http.HttpToolError):
        return exc.status
    if isinstance(exc, httpx2.HTTPStatusError):
        return exc.response.status_code
    return None


async def _run_mcp(
    db: Database, tool: Tool, inputs: dict[str, Any], connection: Connection | None
) -> Any:
    if connection is None or not connection.url:
        raise ToolError(f"tool {tool.name!r} isn't linked to an MCP server")
    config = McpToolConfig.model_validate(tool.config)
    auth = await mcp_auth.provider(db, connection.id, connection.url)
    try:
        return await mcp_client.call_tool(connection.url, auth, config.remote_name, inputs)
    except BaseException as exc:
        inner = mcp_client.unwrap(exc)
        if isinstance(inner, mcp_auth.SignInNeeded):
            await connections.set_status(db, connection.id, "needs_reauth", error="needs a new sign-in")
            raise ToolError(
                f"{connection.display_name} needs you to sign in again. Reconnect it on the Connections page."
            ) from None
        if inner is not exc and isinstance(inner, Exception):
            raise inner from None
        raise


async def _run_tool(
    db: Database,
    tool: Tool,
    inputs: dict[str, Any],
    secret_values: dict[str, str],
    connection: Connection | None,
) -> Any:
    if tool.kind == "http":
        return await http.run(
            HttpToolConfig.model_validate(tool.config),
            tool.input_schema,
            inputs,
            secret_values,
            allowed_hosts=connection.allowed_hosts if connection else None,
        )
    if tool.kind == "builtin":
        impl = base.get(tool.name)
        if impl is None:
            raise ToolError(f"builtin tool {tool.name!r} has a db row but no registered code")
        return await impl.run(inputs, secret_values)
    if tool.kind == "mcp":
        return await _run_mcp(db, tool, inputs, connection)
    # TODO: code executor.
    raise ToolError(f"running {tool.kind} tools isn't implemented yet")


async def call_tool(db: Database, tool_name: str, inputs: dict[str, Any]) -> Any:
    """Raises ToolError on any failure. Keeps the tool's connection status current."""
    tool = await tools.get_by_name(db, tool_name)
    if tool is None:
        raise ToolError(f"no tool named {tool_name!r}")
    connection = await _connection(db, tool)
    secret_values = await _load_secrets(db, tool, connection)
    try:
        result = await _run_tool(db, tool, inputs, secret_values, connection)
    except ToolError:
        raise
    except Exception as exc:
        message = _scrub(f"{type(exc).__name__}: {exc}", secret_values)
        if connection is not None:
            code = _status_code(exc)
            if code == 403 and connection.type == "oauth":
                # Usually a missing scope or an API not enabled, not a lost sign-in.
                message += f" ({connection.display_name} may not have allowed this; sign in again with the access it needs)"
            elif code in (401, 403):
                await connections.set_status(
                    db, connection.id, "needs_reauth", error=f"rejected the key (HTTP {code})"
                )
                message += f" ({connection.display_name} rejected the key; replace it on the Connections page)"
            elif (code is not None and code >= 500) or isinstance(exc, httpx2.TransportError):
                await connections.set_status(db, connection.id, "error", error=message[:300])
        raise ToolError(message) from None
    if connection is not None:
        await connections.set_status(db, connection.id, "connected")
    return _scrub_value(result, secret_values)


async def try_http(
    db: Database,
    config: HttpToolConfig,
    inputs: dict[str, Any],
    *,
    connection_id: str | None,
    secret_names: list[str],
) -> http.HttpResponse:
    """Send a draft http tool's request without saving it; any status comes back.
    Raises ToolError, scrubbed, if it can't be sent."""
    secret_values: dict[str, str] = {}
    allowed_hosts = None
    connection = None
    if secret_names:
        draft = Tool.model_construct(name="draft", kind="http", secrets=secret_names, connection_id=connection_id)
        connection = await _connection(db, draft)
        secret_values = await _load_secrets(db, draft, connection)
        allowed_hosts = connection.allowed_hosts
    try:
        response = await http.send(config, inputs, secret_values, allowed_hosts=allowed_hosts)
    except Exception as exc:
        raise ToolError(_scrub(f"{type(exc).__name__}: {exc}", secret_values)) from None
    if connection is not None and (response.status == 401 or (response.status == 403 and connection.type != "oauth")):
        await connections.set_status(
            db, connection.id, "needs_reauth", error=f"rejected the key (HTTP {response.status})"
        )
    return http.HttpResponse(response.status, _scrub_value(response.body, secret_values))


async def resolve_inputs(db: Database, inputs: Any, *, at: datetime | None = None) -> Any:
    """Replace every `{"$state": key}` with that state value and every `{"$now": {...}}`
    with a time, at any depth."""
    at = at or datetime.now().astimezone()
    if (key := state_ref(inputs)) is not None:
        entry = await state.get(db, key)
        if entry is None:
            raise ToolError(f"input state key {key!r} isn't set yet")
        return entry.value
    try:
        spec = now_ref(inputs)
    except ValueError as exc:
        raise ToolError(f'bad "$now" input: {exc}') from None
    if spec is not None:
        return spec.resolve(at)
    if isinstance(inputs, dict):
        return {k: await resolve_inputs(db, v, at=at) for k, v in inputs.items()}
    if isinstance(inputs, list):
        return [await resolve_inputs(db, v, at=at) for v in inputs]
    return inputs


@dataclass(frozen=True)
class RunResult:
    status: RunStatus
    changed: bool = False  # output differed from the stored value


async def _run(db: Database, automation: Automation) -> bool:
    inputs = await resolve_inputs(db, automation.inputs)
    output = await call_tool(db, automation.tool, inputs)
    return await state.write(
        db, automation.output_key, output, source=source_for(automation.id)
    )


async def run_automation(
    db: Database, automation: Automation, *, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> RunResult:
    """Never raises for a failing automation."""
    error: str | None = None
    status: RunStatus = "ok"
    changed = False
    try:
        with calling_as(Caller("automation", automation_id=automation.id)):
            changed = await asyncio.wait_for(_run(db, automation), timeout)
    except TimeoutError:
        status, error = "timeout", f"timed out after {timeout:g}s"
    except ToolError as exc:
        status, error = "error", str(exc)
    except Exception as exc:
        log.exception("automation %s crashed", automation.id)
        status, error = "error", f"internal error: {type(exc).__name__}"

    if status != "ok":
        await state.mark_stale(db, source=source_for(automation.id))
    await automations.record_run(db, automation.id, status, error=error)
    log.info("automation %r (%s): %s%s", automation.name, automation.id,
             status if status != "ok" else ("ok, changed" if changed else "ok, unchanged"),
             f" - {error}" if error else "")
    return RunResult(status, changed)
