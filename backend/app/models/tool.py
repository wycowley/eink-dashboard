"""Tool definitions.

Every kind, including `builtin`, is a row in the `tools` table: the shared
fields are columns, and the kind-specific part lives in `config`, validated by
the model registered for that kind in `TOOL_CONFIG_MODELS`. Builtin rows carry
no config of their own (the implementation is Python code in `tools/builtin/`,
dispatched by name through the registry in `tools/base.py`) and are seeded and
updated only by migrations, never through the API: `ToolCreate.kind` excludes
`builtin` so a client can never create or smuggle a tool into that kind, and
`api/tools.py` rejects update/delete on existing builtin rows. Adding a new
kind means adding a config model here and an executor in `tools/`.
"""

from typing import Any, Literal

from pydantic import Field, model_validator

from .common import Model, Stored
from .namespace import NAME_PATTERN

ToolKind = Literal["builtin", "http", "mcp", "code"]
StoredToolKind = Literal["http", "mcp", "code"]

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]


class HttpToolConfig(Model):
    """A declarative API call. `{name}` placeholders in url/query/headers/body are
    filled from the tool's inputs, and `{secret:name}` from its secrets, at run time."""

    method: HttpMethod = "GET"
    url: str
    query: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    # Optional dotted path into the JSON response, e.g. "data.items".
    response_path: str | None = None


class McpToolConfig(Model):
    server_id: str
    remote_name: str


class CodeToolConfig(Model):
    source: str


class BuiltinToolConfig(Model):
    """Builtins take no config: the implementation is the code itself."""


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
    # Discovery group (see models/namespace.py). Independent of connection_id.
    namespace_id: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    output_schema: dict[str, Any] = Field(default_factory=dict)
    # Names of the secrets `run()` needs, e.g. ["weather_api_key"]. Values come from the
    # connection. Names say what the secret is for (not just "api_key"), so agents can
    # tell them apart when wiring up tools and automations.
    secrets: list[str] = Field(default_factory=list)
    connection_id: str | None = None
    config: dict[str, Any]

    @model_validator(mode="after")
    def _validate_config(self) -> "ToolCreate":
        TOOL_CONFIG_MODELS[self.kind].model_validate(self.config)
        return self


class Tool(ToolCreate, Stored):
    # Widened from StoredToolKind: existing rows can be builtin, even though
    # ToolCreate (the request body for create/update) can't set that kind.
    kind: ToolKind
