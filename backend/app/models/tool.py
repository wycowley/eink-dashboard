"""Tool definitions. Kind-specific settings live in `config`, validated by
`TOOL_CONFIG_MODELS`. Builtin rows are seeded by migrations only; the API can't
create, update or delete them.
"""

import unicodedata
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from .common import Model, Stored
from .connection import normalize_hosts
from .namespace import NAME_PATTERN

ToolKind = Literal["builtin", "http", "mcp", "code"]
StoredToolKind = Literal["http", "mcp", "code"]

SecretPlace = Literal["url", "query", "body"]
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


def has_hidden_characters(text: str) -> bool:
    """Characters that are invisible or reorder text, so code could read as something else."""
    return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs") and c not in "\n\t" for c in text)


class CodeToolConfig(Model):
    """Python for `tools/sandbox/`, and what it may reach. Nothing else is allowed."""

    # Defines `async def run(inputs, ctx)`.
    source: str = Field(min_length=1, max_length=50_000)
    # Exact hosts, e.g. "api.example.com". None means no network.
    hosts: list[str] = Field(default_factory=list)
    methods: list[HttpMethod] = Field(default_factory=lambda: ["GET"])
    # `hosts` may be other devices on the local network.
    allow_local: bool = False
    # Where secrets may be sent besides headers.
    secret_places: list[SecretPlace] = Field(default_factory=list)

    @field_validator("source")
    @classmethod
    def _source(cls, source: str) -> str:
        source = source.replace("\r\n", "\n")
        if has_hidden_characters(source):
            raise ValueError("the source has invisible characters; write them as escapes like \\u200b")
        return source

    @field_validator("hosts")
    @classmethod
    def _hosts(cls, hosts: list[str]) -> list[str]:
        return normalize_hosts(hosts)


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
