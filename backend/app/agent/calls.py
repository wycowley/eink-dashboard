"""Calling the user's own tools from a chat, asking first where that is needed."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.db import tools
from app.db.database import Database
from app.models import RequestResult, ToolSnapshot, UserRequest
from app.models.approval import call_fingerprint
from app.runtime.executor import NeedsApproval, ToolError, call_tool
from app.services import approvals

Ask = Callable[[UserRequest], Awaitable[RequestResult]]


async def call_user_tool(
    db: Database, name: str, inputs: dict[str, Any], *, ask: Ask | None, timeout: float | None = None
) -> Any:
    """Raises ToolError or TimeoutError. The timeout doesn't count waiting for the user."""
    tool = await tools.get_by_name(db, name)
    approved_call = None
    # Code that isn't approved yet is refused by the executor, so there's nothing to ask.
    if tool is not None and tool.kind == "code" and await approvals.is_approved(db, tool.id, tool):
        if needed := await approvals.call_request(db, tool, inputs):
            request, fingerprint = needed
            answer = await ask(request) if ask else "can't be asked here"
            if answer != "approved":
                raise NeedsApproval(f"not run: the user's answer was {answer!r}")
            # The card may have been open a while.
            tool = await tools.get_by_name(db, name)
            if (
                tool is None
                or tool.kind != "code"
                or call_fingerprint(tool.id, ToolSnapshot.of(tool), inputs) != fingerprint
            ):
                raise ToolError(f"not run: {name!r} changed while the user was deciding; check it and try again")
            approved_call = fingerprint
    return await asyncio.wait_for(
        call_tool(db, name, inputs, approved_call=approved_call), timeout
    )
