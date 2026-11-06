"""Runs automations: each step is a tool call, and the outputs go to dashboard state.

`call_tool` is the one path from a tool name to its output. Automations, the
"test this tool" endpoint and (later) agents all go through it, so secrets are
loaded and scrubbed the same way everywhere.
"""

import asyncio
import logging
from typing import Any

from app.db import automations, secrets, state, tools
from app.db.database import Database
from app.models import Automation, Tool
from app.models.automation import RunStatus
from app.tools import base  # importing app.tools also registers every builtin

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0


class ToolError(Exception):
    """A tool couldn't be run (missing, unsupported kind, missing secrets) or failed.

    The message is safe to show to the user: secret values are scrubbed out.
    """


def source_for(automation_id: str) -> str:
    """The `source` an automation's state entries are written with."""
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
    # Pass only what the tool declared, not everything on the connection.
    return {name: stored[name] for name in tool.secrets}


def _scrub(message: str, values: dict[str, str]) -> str:
    """Remove secret values from an error message (e.g. an API key in a request URL)."""
    for value in values.values():
        if value:
            message = message.replace(value, "***")
    return message


async def call_tool(db: Database, tool_name: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Run one tool by name with its connection's secrets. Raises ToolError on any failure."""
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


async def _run_steps(db: Database, automation: Automation) -> None:
    outputs: dict[str, Any] = {}
    for i, step in enumerate(automation.steps):
        try:
            result = await call_tool(db, step.tool, step.inputs)
        except ToolError as exc:
            raise ToolError(f"step {i + 1} ({step.tool}): {exc}") from None
        if step.output_key:
            outputs[step.output_key] = result
    # Write only after every step succeeded, so a failed run never leaves a
    # mix of fresh and old values.
    source = source_for(automation.id)
    for key, value in outputs.items():
        await state.set(db, key, value, source=source)


async def run_automation(
    db: Database, automation: Automation, *, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> RunStatus:
    """Run every step, write outputs to state and record the result. Never raises
    for a failing automation, so one bad automation can't break the caller's loop."""
    error: str | None = None
    status: RunStatus = "ok"
    try:
        await asyncio.wait_for(_run_steps(db, automation), timeout)
    except TimeoutError:
        status, error = "timeout", f"timed out after {timeout:g}s"
    except ToolError as exc:
        status, error = "error", str(exc)
    except Exception as exc:  # a bug in our own code; still don't kill the loop
        log.exception("automation %s crashed", automation.id)
        status, error = "error", f"internal error: {type(exc).__name__}"

    if status != "ok":
        # Keep last-good values on screen, flagged so screens can show them as stale.
        await state.mark_stale(db, source=source_for(automation.id))
    await automations.record_run(db, automation.id, status, error=error)
    log.info("automation %r (%s): %s%s", automation.name, automation.id, status,
             f" - {error}" if error else "")
    return status
