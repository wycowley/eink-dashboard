"""Tool definitions. Kind-specific settings live in `config`, validated by
`TOOL_CONFIG_MODELS`. Builtin rows are seeded by migrations only; the API can't
create, update or delete them.
"""

from typing import Any, Literal

from pydantic import Field, model_validator

from .common import Model, Stored
from .namespace import NAME_PATTERN

ToolKind = Literal["builtin", "http", "mcp", "code"]
StoredToolKind = Literal["http", "mcp", "code"]

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]


class HttpToolConfig(Model):
    """`{name}` placeholders are filled from inputs, `{secret:name}` from secrets."""

    method: HttpMethod = "GET"
    url: str
    query: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    # Dotted path into the JSON response, e.g. "data.items".
    response_path: str | None = None


class McpToolConfig(Model):
    """The server is the tool's `mcp` connection."""

    # The tool's name on the server.
    remote_name: str
    # The server says the tool only reads (its `readOnlyHint`).
    read_only: bool = False


class CodeToolConfig(Model):
    source: str


class BuiltinToolConfig(Model):
    pass


TOOL_CONFIG_MODELS: dict[str, type[Model]] = {
    "builtin": BuiltinToolConfig,
    "http": HttpToolConfig,
    "mcp": McpToolConfig,
    "code": CodeToolConfig,
}


class ToolCreate(Model):
    name: str = Field(pattern=NAME_PATTERN)
    description: str
    kind: StoredToolKind
    namespace_id: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    output_schema: dict[str, Any] = Field(default_factory=dict)
    # Descriptive names, e.g. ["weather_api_key"]. Values come from the connection.
    secrets: list[str] = Field(default_factory=list)
    connection_id: str | None = None
    config: dict[str, Any]

    @model_validator(mode="after")
    def _validate_config(self) -> "ToolCreate":
        TOOL_CONFIG_MODELS[self.kind].model_validate(self.config)
        return self


class Tool(ToolCreate, Stored):
    # Existing rows can be builtin even though ToolCreate can't set it.
    kind: ToolKind
