"""Namespaces group tools for discovery: "the things you can do with X".

Each one becomes a Responses API `namespace` in the agent's tool list. Up front
the model sees only its name and description, and it loads the namespace's
deferred tools through `tool_search` when it needs them. So the description is
what decides whether the model ever looks inside.

A namespace is not a connection. Connections are about auth; a keyless API still
needs a namespace, and two accounts for one service share one. Group by service
or API and keep each namespace under ~10 tools.

Builtin tools declare their namespace in code, not here.
"""

from pydantic import Field

from .common import Model, Stored

NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class NamespaceCreate(Model):
    name: str = Field(pattern=NAME_PATTERN)
    # High-level summary of what this group of tools can do.
    description: str = Field(min_length=1)


class Namespace(NamespaceCreate, Stored):
    pass
