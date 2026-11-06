"""Tool definitions, including builtins (seeded by migrations - see models/tool.py).

Builtin rows are read-only here: create/update bodies are typed `ToolCreate`,
which can't set `kind="builtin"`, and update/delete on an existing builtin
row are rejected below. The one thing a user can change on any tool is which
connection it runs with (`PUT /tools/{id}/connection`).
"""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.db import connections, namespaces, tools
from app.models import Tool, ToolCreate
from app.models.common import Model
from app.runtime.executor import ToolError, call_tool

from .deps import DB
from .errors import UNPROCESSABLE, found

router = APIRouter(prefix="/tools", tags=["tools"])


class ToolTestRequest(Model):
    inputs: dict[str, Any] = {}


class ToolConnection(Model):
    connection_id: str | None


async def _check_refs(db: DB, data: ToolCreate) -> None:
    """Turn dangling references into a clear 422 instead of a generic FK conflict."""
    if not await namespaces.get(db, data.namespace_id):
        raise HTTPException(
            UNPROCESSABLE, f"namespace {data.namespace_id} doesn't exist"
        )
    if data.connection_id and not await connections.get(db, data.connection_id):
        raise HTTPException(
            UNPROCESSABLE, f"connection {data.connection_id} doesn't exist"
        )


@router.get("")
async def list_tools(db: DB, namespace_id: str | None = None) -> list[Tool]:
    if namespace_id:
        return await tools.list_by_namespace(db, namespace_id)
    return await tools.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_tool(db: DB, data: ToolCreate) -> Tool:
    await _check_refs(db, data)
    return await tools.create(db, data)


@router.get("/{tool_id}")
async def get_tool(db: DB, tool_id: str) -> Tool:
    return found(await tools.get(db, tool_id), "tool", tool_id)


def _reject_builtin(tool: Tool, action: str) -> None:
    if tool.kind == "builtin":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"builtin tools are defined in code and can't be {action}"
        )


@router.put("/{tool_id}")
async def update_tool(db: DB, tool_id: str, data: ToolCreate) -> Tool:
    _reject_builtin(found(await tools.get(db, tool_id), "tool", tool_id), "edited")
    await _check_refs(db, data)
    return found(await tools.update(db, tool_id, data), "tool", tool_id)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(db: DB, tool_id: str) -> None:
    _reject_builtin(found(await tools.get(db, tool_id), "tool", tool_id), "deleted")
    found(await tools.delete(db, tool_id), "tool", tool_id)


@router.put("/{tool_id}/connection")
async def set_tool_connection(db: DB, tool_id: str, body: ToolConnection) -> Tool:
    found(await tools.get(db, tool_id), "tool", tool_id)
    if body.connection_id and not await connections.get(db, body.connection_id):
        raise HTTPException(UNPROCESSABLE, f"connection {body.connection_id} doesn't exist")
    return found(await tools.set_connection(db, tool_id, body.connection_id), "tool", tool_id)


@router.post("/{tool_id}/test")
async def test_tool(db: DB, tool_id: str, body: ToolTestRequest) -> dict:
    """Run a tool once with the given inputs and return its output (nothing is written to state).
    A failing tool is a 422 whose detail is the (secret-scrubbed) error."""
    tool = found(await tools.get(db, tool_id), "tool", tool_id)
    try:
        return await call_tool(db, tool.name, body.inputs)
    except ToolError as exc:
        raise HTTPException(UNPROCESSABLE, str(exc)) from None
