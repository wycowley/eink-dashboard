"""Maps builtin tool names to their code. Their metadata is a `tools` row like any other kind."""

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
