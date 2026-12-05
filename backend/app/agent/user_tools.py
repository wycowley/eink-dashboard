"""The user's own tools (weather, calendar, MCP, ...) as the agent sees them:
deferred namespaces it finds with hosted tool search, run through the executor."""

import json
from typing import Any

from app.db import namespaces, tools
from app.db.database import Database
from app.runtime.executor import ToolError

from .calls import Ask, call_user_tool
from .tools.base import format_output

# Automation-only: the agent is already an LLM and can't see or pass images directly.
HIDDEN = {"llm_transform", "panel_image"}


def _type(schema: dict[str, Any]) -> str:
    if "anyOf" in schema:
        return " or ".join(_type(option) for option in schema["anyOf"])
    kind = schema.get("type", "any")
    if kind == "array" and isinstance(schema.get("items"), dict):
        return f"array of {_type(schema['items'])}"
    return kind


def describe(description: str, output_schema: dict[str, Any]) -> str:
    """A function definition has no place for what the tool returns, so the
    description carries it: the top-level fields of the output schema."""
    fields = output_schema.get("properties") or {}
    if not fields:
        return description
    returns = ", ".join(f"{name} ({_type(schema)})" for name, schema in fields.items())
    return f"{description}\nReturns: {returns}"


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

    async def call(
        self, name: str, arguments: str, *, ask: Ask | None = None
    ) -> tuple[bool, str]:
        """Returns (ok, output). Never raises: errors go back to the model as text."""
        try:
            inputs = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return False, "invalid arguments: not valid JSON"
        if not isinstance(inputs, dict):
            return False, "invalid arguments: expected a JSON object"
        try:
            result = await call_user_tool(
                self._db, name, inputs, ask=ask, timeout=self._timeout
            )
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
                "description": describe(tool.description, tool.output_schema),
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
