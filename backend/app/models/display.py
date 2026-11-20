from datetime import datetime
from typing import Literal

from .common import Model


class DisplayScreen(Model):
    id: str
    name: str


class PanelStatus(Model):
    """The e-ink panel's last refresh."""

    driver: str
    last_refresh_at: datetime | None = None
    last_refresh_kind: Literal["full", "partial"] | None = None
    partials_since_full: int = 0
    # The last update's failure; cleared by the next one that works.
    error: str | None = None


class DisplayStatus(Model):
    """What the display shows and why."""

    screen_id: str | None
    # pinned: picked by hand. triggered: its `when` holds. home: top of the list.
    reason: Literal["pinned", "triggered", "home", "none"]
    pinned_until: datetime | None = None
    # Enabled screens in knob order.
    screens: list[DisplayScreen]
    # None when there's no panel (off the Pi).
    panel: PanelStatus | None = None


class PinRequest(Model):
    screen_id: str
