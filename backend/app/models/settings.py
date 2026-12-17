"""App-wide settings the user edits in the web app (not `config.py`, which is deploy-time)."""

import re
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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


class TimezoneSetting(Model):
    # IANA name, e.g. "America/Denver"; None uses the system's timezone.
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _known(cls, value: str | None) -> str | None:
        if not value:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"{value!r} isn't a known timezone") from None
        return value


class TimezoneStatus(TimezoneSetting):
    # The timezone in effect, when its name is known.
    effective: str | None = None
    # Local time now, ISO 8601 with offset.
    now: str
