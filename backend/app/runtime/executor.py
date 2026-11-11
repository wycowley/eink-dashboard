"""Runs automations: resolve `$state` inputs, call the tool, write the output to state."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.db import automations, secrets, state, tools
from app.db.database import Database
from app.llm.usage import Caller, calling_as
from app.models import Automation, Tool
from app.models.automation import RunStatus, state_ref
from app.tools import base  # importing registers the builtins

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0


class ToolError(Exception):
    """A tool couldn't run or failed. The message has secrets scrubbed out."""


def source_for(automation_id: str) -> str:
    return f"automation:{automation_id}"


async def _load_secrets(db: Database, tool: Tool) -> dict[str, str]:
    if not tool.secrets:
        return {}
    if not tool.connection_id:
        raise ToolError(
            f"tool {tool.name!r} needs secrets {tool.secrets} but has no connection; "
            "link one with PUT /api/tools/{id}/connection"
        )
    stored = await secrets.get_for_connection(db, tool.connection_id)
    missing = [name for name in tool.secrets if name not in stored]
    if missing:
        raise ToolError(f"connection for tool {tool.name!r} is missing secrets {missing}")
    return {name: stored[name] for name in tool.secrets}


def _scrub(message: str, values: dict[str, str]) -> str:
    for value in values.values():
        if value:
            message = message.replace(value, "***")
    return message


async def call_tool(db: Database, tool_name: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Raises ToolError on any failure."""
    tool = await tools.get_by_name(db, tool_name)
    if tool is None:
        raise ToolError(f"no tool named {tool_name!r}")
    if tool.kind != "builtin":
        # TODO: http/mcp/code executors.
        raise ToolError(f"running {tool.kind} tools isn't implemented yet")
    impl = base.get(tool.name)
    if impl is None:
        raise ToolError(f"builtin tool {tool.name!r} has a db row but no registered code")

    secret_values = await _load_secrets(db, tool)
    try:
        return await impl.run(inputs, secret_values)
    except Exception as exc:
        raise ToolError(_scrub(f"{type(exc).__name__}: {exc}", secret_values)) from None


async def resolve_inputs(db: Database, inputs: Any) -> Any:
    """Replace every `{"$state": key}`, at any depth, with that state value."""
    if (key := state_ref(inputs)) is not None:
        entry = await state.get(db, key)
        if entry is None:
            raise ToolError(f"input state key {key!r} isn't set yet")
        return entry.value
    if isinstance(inputs, dict):
        return {k: await resolve_inputs(db, v) for k, v in inputs.items()}
    if isinstance(inputs, list):
        return [await resolve_inputs(db, v) for v in inputs]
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
