"""Tool definitions. Builtin rows are read-only except for their connection."""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.db import tools
from app.models import Tool, ToolCreate, ToolSnapshot
from app.models.approval import call_fingerprint
from app.models.common import Model
from app.runtime.executor import ToolError, call_tool, resolve_inputs
from app.services import tools as service

from .deps import DB
from .errors import UNPROCESSABLE

router = APIRouter(prefix="/tools", tags=["tools"])


class ToolTestRequest(Model):
    inputs: dict[str, Any] = {}


class ToolConnection(Model):
    connection_id: str | None


@router.get("")
async def list_tools(db: DB, namespace_id: str | None = None) -> list[Tool]:
    if namespace_id:
        return await tools.list_by_namespace(db, namespace_id)
    return await tools.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_tool(db: DB, data: ToolCreate) -> Tool:
    return await service.create(db, data)


@router.get("/{tool_id}")
async def get_tool(db: DB, tool_id: str) -> Tool:
    return await service.get(db, tool_id)


@router.put("/{tool_id}")
async def update_tool(db: DB, tool_id: str, data: ToolCreate) -> Tool:
    return await service.update(db, tool_id, data)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(db: DB, tool_id: str) -> None:
    await service.delete(db, tool_id)


@router.put("/{tool_id}/connection")
async def set_tool_connection(db: DB, tool_id: str, body: ToolConnection) -> Tool:
    return await service.set_connection(db, tool_id, body.connection_id)


@router.post("/{tool_id}/test")
async def test_tool(db: DB, tool_id: str, body: ToolTestRequest) -> Any:
    """Run once without writing state. A failing tool is a 422 with the scrubbed error."""
    tool = await service.get(db, tool_id)
    try:
        inputs = await resolve_inputs(db, body.inputs)
        # The user entered these inputs, which is their approval of this one call.
        approved = (
            call_fingerprint(tool.id, ToolSnapshot.of(tool), inputs) if tool.kind == "code" else None
        )
        return await call_tool(db, tool.name, inputs, approved_call=approved)
    except ToolError as exc:
        raise HTTPException(UNPROCESSABLE, str(exc)) from None
