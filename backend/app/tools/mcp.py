"""Generic remote MCP client: list a server's tools, call one. One connection per call,
like a web API. Auth (an httpx2 `Auth`) comes from the caller."""

from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp_types import CallToolResult, TextContent, Tool

TIMEOUT_SECONDS = 30.0


class McpError(Exception):
    """The server answered with an error, or couldn't be reached."""


@dataclass(frozen=True)
class ServerTools:
    name: str
    title: str | None
    instructions: str | None
    tools: list[Tool]


def _http(auth: httpx2.Auth | None) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(auth=auth, timeout=TIMEOUT_SECONDS)


def unwrap(exc: BaseException) -> BaseException:
    """The SDK raises from task groups: the first real error inside."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


async def list_tools(url: str, auth: httpx2.Auth | None) -> ServerTools:
    async with _http(auth) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            tools: list[Tool] = []
            cursor = None
            while True:
                page = await client.list_tools(cursor=cursor)
                tools.extend(page.tools)
                cursor = page.next_cursor
                if not cursor:
                    break
            info = client.session.server_info
            return ServerTools(
                name=info.name if info else "",
                title=info.title if info else None,
                instructions=client.session.instructions,
                tools=tools,
            )


def _text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


async def call_tool(
    url: str, auth: httpx2.Auth | None, name: str, arguments: dict[str, Any]
) -> Any:
    """Structured output when the tool has it, otherwise `{"text": ...}`."""
    async with _http(auth) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            result = await client.call_tool(name, arguments)
    if result.is_error:
        raise McpError(_text(result) or f"{name} failed")
    if result.structured_content is not None:
        return result.structured_content
    return {"text": _text(result)}
