from datetime import datetime
from typing import Literal

from .common import Model


class DisplayScreen(Model):
    id: str
    name: str


class DisplayStatus(Model):
    """What the display shows and why."""

    screen_id: str | None
    # pinned: picked by hand. triggered: its `when` holds. home: top of the list.
    reason: Literal["pinned", "triggered", "home", "none"]
    pinned_until: datetime | None = None
    # Enabled screens in knob order.
    screens: list[DisplayScreen]


class PinRequest(Model):
    screen_id: str
