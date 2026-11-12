"""Automations: a trigger plus one tool call whose result goes to dashboard state."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .common import Model, Stored

STATE_REF = "$state"


class IntervalSchedule(Model):
    kind: Literal["interval"] = "interval"
    every_seconds: int = Field(ge=60)


class ManualSchedule(Model):
    kind: Literal["manual"] = "manual"


class OnChangeSchedule(Model):
    """Runs when one of `keys` gets a different value."""

    kind: Literal["on_change"] = "on_change"
    keys: list[str] = Field(min_length=1)


Schedule = Annotated[
    IntervalSchedule | ManualSchedule | OnChangeSchedule, Field(discriminator="kind")
]


def state_ref(value: Any) -> str | None:
    """The key if `value` is `{"$state": key}`, else None."""
    if isinstance(value, dict) and len(value) == 1 and STATE_REF in value:
        key = value[STATE_REF]
        return key if isinstance(key, str) else None
    return None



AutomationStatus = Literal["active", "blocked"]
RunStatus = Literal["ok", "error", "timeout"]


class AutomationCreate(Model):
    name: str
    description: str = ""
    schedule: Schedule
    tool: str
    # Values at any depth may be {"$state": key}.
    inputs: dict[str, Any] = Field(default_factory=dict)
    output_key: str = Field(min_length=1)
    enabled: bool = True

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


class Automation(AutomationCreate, Stored):
    # `blocked` when a connection it depends on needs reauth.
    status: AutomationStatus = "active"
    last_run_at: datetime | None = None
    last_run_status: RunStatus | None = None
    last_error: str | None = None
