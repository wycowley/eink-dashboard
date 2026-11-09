"""Namespaces group tools for agent discovery (a Responses API `namespace` each)."""

from pydantic import Field

from .common import Model, Stored

NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class NamespaceCreate(Model):
    name: str = Field(pattern=NAME_PATTERN)
    description: str = Field(min_length=1)


class Namespace(NamespaceCreate, Stored):
    pass
