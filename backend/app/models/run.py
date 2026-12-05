"""The run log: one entry per automation run."""

from datetime import datetime
from typing import Literal

from .automation import RunStatus
from .common import Model

RunTrigger = Literal["schedule", "on_change", "manual"]


class AutomationRun(Model):
    id: str
    automation_id: str
    # As it was named when it ran.
    automation_name: str
    triggered_by: RunTrigger
    started_at: datetime
    duration_ms: int
    status: RunStatus
    # Whether its output differed from the stored value.
    changed: bool
    error: str | None = None
    # LLM calls the run made.
    tokens: int = 0
    cost_usd: float | None = None
