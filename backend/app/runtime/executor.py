"""Runs automations: resolve `$state`/`$now` inputs, call the tool, write the output to state."""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx2

from app.auth import mcp as mcp_auth
from app.auth import oauth, providers
from app.db import approvals, automations, connections, runs, secrets, state, tools
from app.db.database import Database, new_id, now
from app.llm.usage import Caller, calling_as
from app.models import (
    Automation,
    CodeToolConfig,
    Connection,
    McpToolConfig,
    Tool,
    ToolSnapshot,
)
from app.models.approval import call_fingerprint
from app.models.automation import RunStatus, now_ref, state_ref
from app.models.run import RunTrigger
from app.tools import base  # importing registers the builtins
from app.tools import mcp as mcp_client
from app.tools.sandbox import RequestRecord, SandboxError, SandboxResult, run_code
from app.tools.schema import with_defaults

from . import flows

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0


class ToolError(Exception):
    """A tool couldn't run or failed. The message has secrets scrubbed out."""


class NeedsApproval(ToolError):
    """The user hasn't approved this."""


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


async def _note_responses(db: Database, connection: Connection, requests: list[RequestRecord]) -> None:
    """Keeps the connection's status from the requests that carried its secrets."""
    statuses = [r.status for r in requests if r.secrets and r.status]
    rejected = {401} if connection.type == "oauth" else {401, 403}
    if code := next((s for s in statuses if s in rejected), None):
        await connections.set_status(
            db, connection.id, "needs_reauth", error=f"rejected the key (HTTP {code})"
        )
    elif any(200 <= s < 300 for s in statuses):
        await connections.set_status(db, connection.id, "connected")


async def _sandbox(
    db: Database,
    config: CodeToolConfig,
    input_schema: dict[str, Any],
    inputs: dict[str, Any],
    secret_values: dict[str, str],
    connection: Connection | None,
) -> SandboxResult:
    requests: list[RequestRecord] = []
    try:
        result = await run_code(
            config,
            input_schema,
            inputs,
            secret_values,
            secret_hosts=connection.allowed_hosts if connection else [],
        )
        requests = result.requests
        return result
    except SandboxError as exc:
        requests = exc.requests
        raise
    finally:
        if connection is not None:
            await _note_responses(db, connection, requests)


async def _run_tool(
    db: Database,
    tool: Tool,
    inputs: dict[str, Any],
    secret_values: dict[str, str],
    connection: Connection | None,
) -> Any:
    if tool.kind == "builtin":
        impl = base.get(tool.name)
        if impl is None:
            raise ToolError(f"builtin tool {tool.name!r} has a db row but no registered code")
        return await impl.run(inputs, secret_values)
    if tool.kind == "mcp":
        return await _run_mcp(db, tool, inputs, connection)
    try:
        config = CodeToolConfig.model_validate(tool.config)
        result = await _sandbox(db, config, tool.input_schema, inputs, secret_values, connection)
    except SandboxError as exc:
        message = _scrub(str(exc), secret_values)
        raise ToolError(message + _rejected(connection, exc.requests)) from None
    return result.output


def _rejected(connection: Connection | None, requests: list[RequestRecord]) -> str:
    """What to do when a failed run's key or sign-in was refused."""
    codes = {r.status for r in requests if r.secrets}
    if connection is None:
        return ""
    if connection.type == "oauth" and 403 in codes:
        return f" ({connection.display_name} may not have allowed this; sign in again with the access it needs)"
    if codes & {401, 403}:
        return f" ({connection.display_name} rejected the key; replace it on the Connections page)"
    return ""


def uses_defaults(tool: Tool, inputs: dict[str, Any]) -> bool:
    """Whether these are exactly the inputs the user approved with the tool."""
    given, saved = (
        json.dumps(with_defaults(i, tool.input_schema), sort_keys=True) for i in (inputs, {})
    )
    return given == saved


async def _check_approved(
    db: Database,
    tool: Tool,
    inputs: dict[str, Any],
    automation: Automation | None,
    approved_call: str | None,
) -> None:
    """Code tools only run as approved. One that can send data out also needs its
    automation approved, or its inputs when called directly."""
    snapshot = ToolSnapshot.of(tool)
    if not await approvals.is_approved(db, tool.id, snapshot):
        raise NeedsApproval(f"the user hasn't approved {tool.name!r} as it is now")
    if not snapshot.hosts:
        return
    if automation is not None:
        # After the inputs were read, so a state value can't change in between.
        current = await flows.snapshot(db, automation.id, automation, tool)
        if not await approvals.is_approved(db, automation.id, current):
            raise NeedsApproval("waiting for the user to approve what this automation sends out")
    elif not uses_defaults(tool, inputs) and approved_call != call_fingerprint(tool.id, snapshot, inputs):
        raise NeedsApproval(f"the user hasn't approved calling {tool.name!r} with these inputs")


async def call_tool(
    db: Database,
    tool_name: str,
    inputs: dict[str, Any],
    *,
    automation: Automation | None = None,
    approved_call: str | None = None,
) -> Any:
    """Raises ToolError on any failure. Keeps the tool's connection status current.
    `approved_call`: the `call_fingerprint` of a direct call the user approved."""
    tool = await tools.get_by_name(db, tool_name)
    if tool is None:
        raise ToolError(f"no tool named {tool_name!r}")
    # Before anything else: the row that is checked is the row that runs.
    if tool.kind == "code":
        await _check_approved(db, tool, inputs, automation, approved_call)
    if automation is not None and automation.status == "needs_approval":
        await automations.set_status(db, automation.id, "active")
        automation.status = "active"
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
    if connection is not None and tool.kind != "code":
        await connections.set_status(db, connection.id, "connected")
    return _scrub_value(result, secret_values)


@dataclass(frozen=True)
class DraftRun:
    ok: bool
    output: Any
    error: str | None
    requests: list[RequestRecord]
    logs: str


async def run_draft(
    db: Database,
    config: CodeToolConfig,
    inputs: dict[str, Any],
    *,
    input_schema: dict[str, Any],
    secrets: list[str],
    connection_id: str | None,
) -> DraftRun:
    """Run code that isn't saved. The caller must have the user's approval for what it
    may reach (agent/tools/code.py). Raises ToolError if it can't start."""
    draft = Tool.model_construct(name="draft", kind="code", secrets=secrets, connection_id=connection_id)
    connection = await _connection(db, draft)
    secret_values = await _load_secrets(db, draft, connection)
    try:
        result = await _sandbox(db, config, input_schema, inputs, secret_values, connection)
    except SandboxError as exc:
        return DraftRun(False, None, _scrub(str(exc), secret_values), exc.requests, exc.logs)
    return DraftRun(
        True, _scrub_value(result.output, secret_values), None, result.requests, result.logs
    )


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
    origins = await flows.made_from(db, automation)
    output = await call_tool(db, automation.tool, inputs, automation=automation)
    return await state.write(
        db, automation.output_key, output, source=source_for(automation.id), origins=origins
    )


async def run_automation(
    db: Database,
    automation: Automation,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    triggered_by: RunTrigger = "manual",
) -> RunResult:
    """Never raises for a failing automation."""
    error: str | None = None
    status: RunStatus = "ok"
    changed = False
    run_id, started_at, started = new_id(), now(), time.monotonic()
    try:
        with calling_as(Caller("automation", automation_id=automation.id, run_id=run_id)):
            changed = await asyncio.wait_for(_run(db, automation), timeout)
    except TimeoutError:
        status, error = "timeout", f"timed out after {timeout:g}s"
    except NeedsApproval as exc:
        status, error = "error", str(exc)
        if automation.status != "needs_approval":
            await automations.set_status(db, automation.id, "needs_approval")
            automation.status = "needs_approval"
    except ToolError as exc:
        status, error = "error", str(exc)
    except Exception as exc:
        log.exception("automation %s crashed", automation.id)
        status, error = "error", f"internal error: {type(exc).__name__}"

    # Paused for approval: its last value stays as it was.
    if status != "ok" and automation.status != "needs_approval":
        await state.mark_stale(db, source=source_for(automation.id))
    await automations.record_run(db, automation.id, status, error=error)
    try:
        await runs.record(
            db,
            run_id=run_id,
            automation_id=automation.id,
            automation_name=automation.name,
            triggered_by=triggered_by,
            started_at=started_at,
            duration_ms=int((time.monotonic() - started) * 1000),
            status=status,
            changed=changed,
            error=error,
        )
    except Exception:
        log.exception("couldn't log run of automation %s", automation.id)
    log.info("automation %r (%s): %s%s", automation.name, automation.id,
             status if status != "ok" else ("ok, changed" if changed else "ok, unchanged"),
             f" - {error}" if error else "")
    return RunResult(status, changed)
