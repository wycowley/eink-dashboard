"""Dashboard state: the only data screens can read."""

import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import model_validator

from .common import Model

_DURATION = re.compile(r"^(\d+)([mhdw])$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
TIME_OPS = ("within", "older_than")


def parse_duration(text: str) -> timedelta | None:
    """`"5m"`, `"2h"`, `"1d"` or `"1w"`; None if it isn't one."""
    match = _DURATION.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    amount, unit = match.groups()
    return timedelta(**{_UNITS[unit]: int(amount)})


class StateEntry(Model):
    key: str
    value: Any
    # e.g. "automation:<id>" or "user".
    source: str | None = None
    # The producer is failing; the value is last-good.
    stale: bool = False
    updated_at: datetime


class StateCondition(Model):
    """True when the state value at `key` (then `path`) compares to `value` with `op`.

    `within` / `older_than` read the value as a time (ISO 8601 or unix seconds) and take a
    duration like `"5m"`, compared against now.
    """

    key: str
    # Dot-separated, into the value: "messages.0.date". Numbers index lists.
    path: str | None = None
    op: Literal["exists", "eq", "ne", "gt", "lt", "truthy", "within", "older_than"] = "truthy"
    value: Any = None

    @model_validator(mode="after")
    def _duration(self) -> "StateCondition":
        if self.op in TIME_OPS and parse_duration(self.value) is None:
            raise ValueError(f"{self.op} takes a duration like 5m, 2h, 1d or 1w, got {self.value!r}")
        return self
