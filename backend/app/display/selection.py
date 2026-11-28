"""Which screen the display shows.

Enabled screens form a list ordered by priority, highest first; the top one is home.
A screen whose `rules.when` holds takes over. A manual pick (web app or knob) wins for
PIN_DURATION, unless a screen becomes triggered that wasn't when it was picked.
The pin is kept in memory: a restart just ends it early.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.db import screens as screen_repo
from app.db import state as state_repo
from app.db.database import Database
from app.models import Screen

from .conditions import holds

PIN_DURATION = timedelta(minutes=15)

Reason = Literal["pinned", "triggered", "home", "none"]


@dataclass(frozen=True)
class Pin:
    screen_id: str
    until: datetime
    # Screens already triggered when picked; only a new trigger ends the pin.
    triggered: frozenset[str]


@dataclass(frozen=True)
class Choice:
    screen: Screen | None
    reason: Reason
    # In knob order.
    screens: list[Screen]
    pinned_until: datetime | None = None


def triggered_ids(screens: list[Screen], state: dict[str, Any], now: datetime) -> frozenset[str]:
    return frozenset(
        s.id for s in screens if s.rules.when is not None and holds(s.rules.when, state, now)
    )


def pin_holds(pin: Pin | None, screens: list[Screen], triggered: frozenset[str], now: datetime) -> bool:
    if pin is None or now >= pin.until:
        return False
    if not any(s.id == pin.screen_id for s in screens):
        return False
    return not (triggered - pin.triggered - {pin.screen_id})


def choose(screens: list[Screen], state: dict[str, Any], pin: Pin | None, now: datetime) -> Choice:
    """`screens` are the enabled ones, highest priority first."""
    triggered = triggered_ids(screens, state, now)
    if pin_holds(pin, screens, triggered, now):
        screen = next(s for s in screens if s.id == pin.screen_id)
        return Choice(screen, "pinned", screens, pin.until)
    for screen in screens:
        if screen.id in triggered:
            return Choice(screen, "triggered", screens)
    if screens:
        return Choice(screens[0], "home", screens)
    return Choice(None, "none", screens)


class Selector:
    """Holds the manual pin. One per app (`app.state.selector`)."""

    def __init__(self, db: Database, now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.db = db
        self.now = now
        self._pin: Pin | None = None

    async def _load(self) -> tuple[list[Screen], dict[str, Any]]:
        screens = await screen_repo.list_all(self.db, enabled_only=True)
        return screens, await state_repo.snapshot(self.db)

    async def active(self) -> Choice:
        screens, state = await self._load()
        choice = choose(screens, state, self._pin, self.now())
        if choice.reason != "pinned":
            self._pin = None
        return choice

    async def pin(self, screen_id: str) -> Choice | None:
        """None if no enabled screen has that id."""
        screens, state = await self._load()
        if not any(s.id == screen_id for s in screens):
            return None
        now = self.now()
        self._pin = Pin(screen_id, now + PIN_DURATION, triggered_ids(screens, state, now))
        return choose(screens, state, self._pin, now)

    async def step(self, delta: int) -> Choice:
        """Pin the screen `delta` places from the active one, wrapping around."""
        current = await self.active()
        if not current.screens:
            return current
        ids = [s.id for s in current.screens]
        index = ids.index(current.screen.id) if current.screen else 0
        return await self.pin(ids[(index + delta) % len(ids)])

    async def unpin(self) -> Choice:
        self._pin = None
        return await self.active()
