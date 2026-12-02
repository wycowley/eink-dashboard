"""`connect_mcp_server`: the user approves the server, signs in if it asks, and its
tools are saved. The approval card is filled from the URL, never from the model's words."""

import asyncio
from typing import Any
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth.oauth2 import AuthorizationCodeResult
from pydantic import Field

from app.auth import mcp as mcp_auth
from app.db import connections
from app.db.database import new_id
from app.models import ApprovalDetail, ApprovalRequest, SignInRequest
from app.models.common import Model
from app.services import mcp as mcp_service

from .base import AgentTool, ToolContext


MAX_NAMES = 10


class ConnectMcpInput(Model):
    url: str = Field(description="The server's Streamable HTTP endpoint, e.g. https://mcp.notion.com/mcp.")


def _sign_in(ctx: ToolContext, service: str) -> mcp_auth.SignIn | None:
    """Shows a sign-in card and waits for the relay to bring the browser back."""
    if ctx.ask_user is None or ctx.oauth_callbacks is None or not (ctx.relay_url and ctx.origin):
        return None
    ask_user, callbacks = ctx.ask_user, ctx.oauth_callbacks
    waiting: dict[str, Any] = {}

    async def open_page(url: str) -> None:
        state = (parse_qs(urlsplit(url).query).get("state") or [""])[0]
        waiting["state"] = state
        waiting["callback"] = callbacks.expect(state)
        waiting["card"] = asyncio.create_task(
            ask_user(SignInRequest(id=state, service=service, url=url))
        )

    async def wait() -> AuthorizationCodeResult:
        callback, card = waiting["callback"], waiting["card"]
        await asyncio.wait({callback, card}, return_when=asyncio.FIRST_COMPLETED)
        if not callback.done():
            callbacks.forget(waiting["state"])
            raise mcp_auth.SignInStopped(card.result())
        # The callback route closes the card.
        await card
        result = callback.result()
        if result.error or not result.code:
            raise mcp_auth.SignInRefused(result.error_description or result.error or "no code")
        return AuthorizationCodeResult(code=result.code, state=result.state, iss=result.iss)

    return mcp_auth.SignIn(open=open_page, wait=wait)


async def _connect(ctx: ToolContext, data: ConnectMcpInput) -> dict[str, Any]:
    try:
        url = mcp_service.check_url(data.url)
    except mcp_service.InvalidServerUrl as exc:
        return {"result": "invalid_url", "error": str(exc)}
    host = mcp_service.host_of(url)

    # A server the user already approved is reconnected without asking again.
    if await connections.get_by_url(ctx.db, url) is None:
        if ctx.ask_user is None:
            raise RuntimeError("can't ask the user to approve a server here")
        answer = await ctx.ask_user(
            ApprovalRequest(
                id=new_id(),
                title=f"Connect to {host}?",
                summary=(
                    "Your dashboard will connect to this MCP server, and you may be asked to "
                    "sign in on its site. Its tools become available to the agent and your "
                    "automations."
                ),
                details=[ApprovalDetail(label="Server", value=url)],
                warning="Only connect servers you trust. Anything they send back is treated as untrusted.",
                approve_label="Connect",
            )
        )
        if answer != "approved":
            return {"result": answer}

    redirect_uri = (
        mcp_auth.redirect_uri(ctx.relay_url, ctx.origin) if ctx.relay_url and ctx.origin else None
    )
    result = await mcp_service.connect(
        ctx.db,
        url,
        sign_in=_sign_in(ctx, host),
        redirect_uri=redirect_uri,
        journal=ctx.journal,
    )
    out: dict[str, Any] = {"result": result.outcome}
    if result.connection:
        out |= {"connection_id": result.connection.id, "server": result.connection.display_name}
    if result.error:
        out["error"] = result.error
    for key in ("added", "updated", "removed", "kept"):
        if names := getattr(result, key):
            out[f"tools_{key}"] = names[:MAX_NAMES]
            if len(names) > MAX_NAMES:
                out[f"tools_{key}_count"] = len(names)
    return out


CONNECT_MCP_SERVER = AgentTool(
    name="connect_mcp_server",
    description=(
        "Connect a remote MCP server (or reconnect one) and save its tools. The user "
        "approves a new server first and may sign in on its site; you never see "
        "credentials. Returns result: connected (with some of the tool names added, updated "
        "or removed, and counts), declined, cancelled, timed_out, needs_sign_in, invalid_url or failed "
        "(with error). Don't ask again after declined."
    ),
    input_model=ConnectMcpInput,
    handler=_connect,
)
