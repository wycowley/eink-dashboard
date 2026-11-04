"""Dashboard state: the only data screens can read."""

from datetime import datetime
from typing import Any, Literal

from .common import Model


class StateEntry(Model):
    key: str
    value: Any
    # What wrote it, e.g. "automation:<id>" or "system".
    source: str | None = None
    # Set when the producer is failing, so screens can show last-good values marked stale.
    stale: bool = False
    updated_at: datetime


class StateCondition(Model):
    """True when the state value at `key` compares to `value` with `op`."""

    key: str
    op: Literal["exists", "eq", "ne", "gt", "lt", "truthy"] = "truthy"
    value: Any = None
