"""Automations: a trigger plus one tool call whose result goes to dashboard state."""

import re
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from .common import Model, Stored
from .cron import parse_cron

STATE_REF = "$state"
TIME_REF = "$now"

_OFFSET = re.compile(r"^(-?\d+)([mhdw])$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


class IntervalSchedule(Model):
    kind: Literal["interval"] = "interval"
    every_seconds: int = Field(ge=60)


class CronSchedule(Model):
    """Standard 5-field cron (`min hour dom month dow`), evaluated in local time."""

    kind: Literal["cron"] = "cron"
    expression: str = Field(min_length=1)

    @field_validator("expression")
    @classmethod
    def _valid_cron(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        parse_cron(cleaned)
        return cleaned


class ManualSchedule(Model):
    kind: Literal["manual"] = "manual"


class OnChangeSchedule(Model):
    """Runs when one of `keys` gets a different value."""

    kind: Literal["on_change"] = "on_change"
    keys: list[str] = Field(min_length=1)


Schedule = Annotated[
    IntervalSchedule | CronSchedule | ManualSchedule | OnChangeSchedule,
    Field(discriminator="kind"),
]


def state_ref(value: Any) -> str | None:
    """The key if `value` is `{"$state": key}`, else None."""
    if isinstance(value, dict) and len(value) == 1 and STATE_REF in value:
        key = value[STATE_REF]
        return key if isinstance(key, str) else None
    return None


class NowRef(Model):
    """`{"$now": {...}}`: the run time, shifted by `offset`, then rounded down to `start_of`."""

    offset: str | None = None  # e.g. "7d", "-2h", "30m", "1w"
    start_of: Literal["hour", "day", "week", "month"] | None = None
    format: Literal["iso", "date", "unix"] = "iso"

    @field_validator("offset")
    @classmethod
    def _offset(cls, value: str | None) -> str | None:
        if value is not None and not _OFFSET.match(value):
            raise ValueError(f"offset {value!r} must look like 30m, -2h, 7d or 1w")
        return value

    def resolve(self, now: datetime) -> str | int:
        at = now.astimezone()
        if self.offset:
            amount, unit = _OFFSET.match(self.offset).groups()  # type: ignore[union-attr]
            at += timedelta(**{_UNITS[unit]: int(amount)})
        if self.start_of:
            at = at.replace(minute=0, second=0, microsecond=0)
            if self.start_of != "hour":
                at = at.replace(hour=0)
            if self.start_of == "week":
                at -= timedelta(days=at.weekday())  # Monday
            elif self.start_of == "month":
                at = at.replace(day=1)
        else:
            at = at.replace(microsecond=0)
        if self.format == "date":
            return at.date().isoformat()
        if self.format == "unix":
            return int(at.timestamp())
        return at.isoformat()


def now_ref(value: Any) -> NowRef | None:
    """The parsed spec if `value` is `{"$now": {...}}`, else None. Raises on a bad spec."""
    if isinstance(value, dict) and len(value) == 1 and TIME_REF in value:
        spec = value[TIME_REF]
        if not isinstance(spec, dict):
            raise ValueError(f'"$now" takes an object like {{"offset": "7d"}}, got {spec!r}')
        return NowRef.model_validate(spec)
    return None


def check_refs(value: Any) -> None:
    """Raise ValueError for a malformed `$now` anywhere in `value`."""
    try:
        if now_ref(value) is not None:
            return
    except ValidationError as exc:
        raise ValueError(f'bad "$now": {exc.errors()[0]["msg"]}') from None
    if isinstance(value, dict):
        for v in value.values():
            check_refs(v)
    elif isinstance(value, list):
        for v in value:
            check_refs(v)



AutomationStatus = Literal["active", "blocked", "needs_approval"]
RunStatus = Literal["ok", "error", "timeout"]


class AutomationCreate(Model):
    name: str
    description: str = ""
    schedule: Schedule
    tool: str
    # Values at any depth may be {"$state": key} or {"$now": {...}}.
    inputs: dict[str, Any] = Field(default_factory=dict)
    output_key: str = Field(min_length=1)
    enabled: bool = True

    @field_validator("inputs")
    @classmethod
    def _inputs(cls, value: dict[str, Any]) -> dict[str, Any]:
        check_refs(value)
        return value

    @model_validator(mode="after")
    def _no_self_trigger(self) -> "AutomationCreate":
        if isinstance(self.schedule, OnChangeSchedule) and self.output_key in self.schedule.keys:
            raise ValueError(f"an automation can't trigger on its own output {self.output_key!r}")
        return self


class AutomationPatch(Model):
    """A partial update: only the fields that are set change."""

    name: str | None = None
    description: str | None = None
    schedule: Schedule | None = None
    tool: str | None = None
    inputs: dict[str, Any] | None = None
    output_key: str | None = None
    enabled: bool | None = None

    @field_validator("inputs")
    @classmethod
    def _inputs(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        check_refs(value)
        return value


class Automation(AutomationCreate, Stored):
    # `blocked`: a connection it depends on needs reauth. `needs_approval`: its runs are
    # refused until the user approves it, which each run checks again.
    status: AutomationStatus = "active"
    last_run_at: datetime | None = None
    last_run_status: RunStatus | None = None
    last_error: str | None = None
