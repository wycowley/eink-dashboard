"""The user's own tools (weather, calendar, MCP, ...) as the agent sees them:
deferred namespaces it finds with hosted tool search, run through the executor."""

import asyncio
import json
from typing import Any

from app.db import namespaces, tools
from app.db.database import Database
from app.runtime.executor import ToolError, call_tool

from .tools.base import format_output

# Not offered to the agent, which is already an LLM.
HIDDEN = {"llm_transform"}


class UserTools:
    def __init__(
        self, db: Database, definitions: list[dict[str, Any]], names: set[str], timeout: float
    ):
        self._db = db
        # What the model is told about the tools, in the Responses API's format:
        # one `namespace` per group, plus `tool_search`.
        self.definitions = definitions
        self._names = names
        self._timeout = timeout

    def has(self, name: str) -> bool:
        return name in self._names

    async def call(self, name: str, arguments: str) -> tuple[bool, str]:
        """Returns (ok, output). Never raises: errors go back to the model as text."""
        try:
            inputs = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return False, "invalid arguments: not valid JSON"
        if not isinstance(inputs, dict):
            return False, "invalid arguments: expected a JSON object"
        try:
            result = await asyncio.wait_for(call_tool(self._db, name, inputs), self._timeout)
        except TimeoutError:
            return False, f"timed out after {self._timeout:g}s"
        except ToolError as exc:
            return False, str(exc)
        return True, format_output(result)


async def load_user_tools(db: Database, *, timeout: float) -> UserTools:
    """Read the tool registry and describe it to the model."""
    functions_by_namespace: dict[str, list[dict[str, Any]]] = {}
    names = set()
    for tool in await tools.list_all(db):
        if tool.name in HIDDEN:
            continue
        names.add(tool.name)
        functions_by_namespace.setdefault(tool.namespace_id, []).append(
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
                "strict": False,
                "defer_loading": True,
            }
        )
    definitions: list[dict[str, Any]] = [
        {
            "type": "namespace",
            "name": namespace.name,
            "description": namespace.description,
            "tools": functions_by_namespace[namespace.id],
        }
        for namespace in await namespaces.list_all(db)
        if namespace.id in functions_by_namespace
    ]
    if definitions:
        definitions.append({"type": "tool_search"})
    return UserTools(db, definitions, names, timeout)
