"""App-wide settings the user edits in the web app (not `config.py`, which is deploy-time)."""

import re
from datetime import datetime, time

from pydantic import field_validator

from .common import Model

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class QuietHours(Model):
    """Daily local-time window when interval automations don't run. Wraps past midnight
    when `end` is before `start`."""

    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, value: str) -> str:
        if not _HHMM.match(value):
            raise ValueError(f"{value!r} must look like 22:00")
        return value

    def contains(self, local: datetime) -> bool:
        if not self.enabled or self.start == self.end:
            return False
        at = local.time().replace(second=0, microsecond=0)
        start, end = time.fromisoformat(self.start), time.fromisoformat(self.end)
        if start < end:
            return start <= at < end
        return at >= start or at < end


class QuietHoursStatus(QuietHours):
    # Whether the window covers the server's local time now.
    active: bool = False
