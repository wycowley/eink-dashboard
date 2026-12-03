"""Dashboard state: the only data screens can read."""

import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from .common import Model

_DURATION = re.compile(r"^(\d+)([mhdw])$")
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
TIME_OPS = ("within", "older_than")
MAX_CONDITION_DEPTH = 8


def parse_duration(text: str) -> timedelta | None:
    """`"5m"`, `"2h"`, `"1d"` or `"1w"`; None if it isn't one."""
    match = _DURATION.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    amount, unit = match.groups()
    return timedelta(**{_UNITS[unit]: int(amount)})


def parse_hhmm(text: str) -> int | None:
    """Parse `"HH:MM"` (00:00–23:59) into minutes since midnight, or None."""
    match = _HHMM.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


class StateEntry(Model):
    key: str
    value: Any
    # e.g. "automation:<id>" or "user".
    source: str | None = None
    # The producer is failing; the value is last-good.
    stale: bool = False
    updated_at: datetime


ConditionOp = Literal[
    "exists",
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "truthy",
    "within",
    "older_than",
    "time_between",
]


def _condition_depth(cond: "StateCondition") -> int:
    if cond.all is not None:
        return 1 + max((_condition_depth(c) for c in cond.all), default=0)
    if cond.any is not None:
        return 1 + max((_condition_depth(c) for c in cond.any), default=0)
    if cond.not_ is not None:
        return 1 + _condition_depth(cond.not_)
    return 1


class StateCondition(Model):
    """A leaf state comparison, a `time_between` window, or a compound (`all`/`any`/`not`) condition.

    `within` / `older_than` read the value as a time (ISO 8601 or unix seconds) and take a
    duration like `"5m"`, compared against now. `time_between` takes `["HH:MM", "HH:MM"]`
    and supports overnight ranges like `["22:00", "06:00"]`.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str | None = None
    # Dot-separated, into the value: "messages.0.date". Numbers index lists.
    path: str | None = None
    op: ConditionOp = "truthy"
    value: Any = None
    all: list["StateCondition"] | None = None
    any: list["StateCondition"] | None = None
    not_: "StateCondition | None" = Field(default=None, alias="not")

    @model_validator(mode="after")
    def _validate(self) -> "StateCondition":
        compounds = sum(x is not None for x in (self.all, self.any, self.not_))
        is_time = self.op == "time_between"
        has_key = self.key is not None
        modes = compounds + int(is_time) + int(has_key)
        if modes != 1:
            raise ValueError(
                "condition must be exactly one of: a state check (`key`), `time_between`, `all`, `any`, or `not`"
            )

        if compounds:
            if self.path is not None or self.value is not None or self.op != "truthy":
                raise ValueError("compound conditions (`all`, `any`, `not`) cannot set `path`, `op`, or `value`")
            if self.all is not None and not self.all:
                raise ValueError("`all` must not be empty")
            if self.any is not None and not self.any:
                raise ValueError("`any` must not be empty")
            if _condition_depth(self) > MAX_CONDITION_DEPTH:
                raise ValueError(f"condition nesting exceeds maximum depth of {MAX_CONDITION_DEPTH}")
            return self

        if is_time:
            if self.path is not None:
                raise ValueError("`time_between` does not take `path`")
            if not isinstance(self.value, list) or len(self.value) != 2:
                raise ValueError('`time_between` takes a 2-item list like ["07:00", "09:00"]')
            start = parse_hhmm(self.value[0])
            end = parse_hhmm(self.value[1])
            if start is None or end is None:
                raise ValueError('`time_between` times must be "HH:MM" (00:00–23:59)')
            if start == end:
                raise ValueError("`time_between` start and end times must differ")
            return self

        if not self.key:
            raise ValueError("`key` must not be empty")
        if self.op in TIME_OPS and parse_duration(self.value) is None:
            raise ValueError(f"{self.op} takes a duration like 5m, 2h, 1d or 1w, got {self.value!r}")
        if self.op == "in" and not isinstance(self.value, list):
            raise ValueError("`in` takes a list of values")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if self.all is not None:
            return {"all": data["all"]}
        if self.any is not None:
            return {"any": data["any"]}
        if self.not_ is not None:
            return {"not": data.get("not", data.get("not_"))}
        if self.op == "time_between":
            return {k: data[k] for k in ("op", "value") if k in data}
        return {k: data[k] for k in ("key", "path", "op", "value") if k in data}


StateCondition.model_rebuild()
