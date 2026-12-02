"""JSON Schema helpers for tool inputs and outputs."""

from typing import Any


def with_defaults(inputs: dict[str, Any], input_schema: dict[str, Any]) -> dict[str, Any]:
    filled = dict(inputs)
    for name, schema in (input_schema.get("properties") or {}).items():
        if filled.get(name) is None and isinstance(schema, dict) and "default" in schema:
            filled[name] = schema["default"]
    return filled


def infer_schema(value: Any, depth: int = 0) -> dict[str, Any]:
    """A JSON Schema sketch of a sample value, for a tool's output schema."""
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    if value is None:
        return {}
    if depth >= 4:
        return {"type": "object" if isinstance(value, dict) else "array"}
    if isinstance(value, list):
        return {"type": "array", "items": infer_schema(value[0], depth + 1)} if value else {"type": "array"}
    return {
        "type": "object",
        "properties": {k: infer_schema(v, depth + 1) for k, v in list(value.items())[:40]},
    }
