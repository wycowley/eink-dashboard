"""Automations: a trigger plus a list of tool calls whose results go to dashboard state."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from .common import Model, Stored


class IntervalSchedule(Model):
    kind: Literal["interval"] = "interval"
    every_seconds: int = Field(ge=60)


class ManualSchedule(Model):
    """Only runs when the user (or a test) triggers it."""

    kind: Literal["manual"] = "manual"


# Add new trigger types (cron, time-of-day, ...) to this union.
Schedule = Annotated[IntervalSchedule | ManualSchedule, Field(discriminator="kind")]


class AutomationStep(Model):
    tool: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    # Dashboard state key to write this step's output to. None keeps it only
    # as input for later steps.
    output_key: str | None = None


AutomationStatus = Literal["active", "blocked"]
RunStatus = Literal["ok", "error", "timeout"]


class AutomationCreate(Model):
    name: str
    description: str = ""
    schedule: Schedule
    steps: list[AutomationStep] = Field(min_length=1)
    enabled: bool = True


class Automation(AutomationCreate, Stored):
    # `blocked` when a connection it depends on needs reauth.
    status: AutomationStatus = "active"
    last_run_at: datetime | None = None
    last_run_status: RunStatus | None = None
    last_error: str | None = None
