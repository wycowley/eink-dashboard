"""Stored tool definitions (http, mcp, code). Builtins live in code and aren't listed here (yet)."""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.db import connections, namespaces, tools
from app.models import Tool, ToolCreate
from app.models.common import Model

from .deps import DB
from .errors import UNPROCESSABLE, found

router = APIRouter(prefix="/tools", tags=["tools"])


class ToolTestRequest(Model):
    inputs: dict[str, Any] = {}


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


@router.put("/{tool_id}")
async def update_tool(db: DB, tool_id: str, data: ToolCreate) -> Tool:
    await _check_refs(db, data)
    return found(await tools.update(db, tool_id, data), "tool", tool_id)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(db: DB, tool_id: str) -> None:
    found(await tools.delete(db, tool_id), "tool", tool_id)


@router.post("/{tool_id}/test")
async def test_tool(db: DB, tool_id: str, body: ToolTestRequest) -> dict:
    """Run a tool once with the given inputs and return its output (nothing is written to state)."""
    found(await tools.get(db, tool_id), "tool", tool_id)
    # TODO: look up the tool in the tools/ registry, load its connection's secrets
    # via auth/, and await tool.run(body.inputs, secrets).
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "tool execution isn't implemented yet")
