"""Dispatch for builtin tools.

Metadata (description, schemas, secrets, namespace, connection) lives in the
`tools` table for every kind, including `builtin` - see `db/migrations`. This
registry only maps a tool's name to the Python code that runs it, which is the
one part a db row can never hold.

Each builtin module registers itself when imported (see `tools/builtin/`).
"""

from typing import Any, Protocol


class BuiltinTool(Protocol):
    name: str

    async def run(self, inputs: dict[str, Any], secrets: dict[str, str]) -> dict[str, Any]: ...


_registry: dict[str, BuiltinTool] = {}


def register(tool: BuiltinTool) -> BuiltinTool:
    if tool.name in _registry:
        raise ValueError(f"builtin tool {tool.name!r} is already registered")
    _registry[tool.name] = tool
    return tool


def get(name: str) -> BuiltinTool | None:
    return _registry.get(name)
