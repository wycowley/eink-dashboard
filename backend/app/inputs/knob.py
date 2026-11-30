"""The screen-switching knob: a KY-040 rotary encoder. Pins: docs/HARDWARE.md.

Clicks are added up until the knob has been still for `settle_seconds`, then applied as
one move, so cranking past several screens costs one refresh.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import Settings
from app.display.driver import on_pi

log = logging.getLogger(__name__)

CLK_PIN, DT_PIN = 5, 6


class Knob:
    """`turn` runs on the event loop; `on_settle` gets the net clicks (+ is clockwise)."""

    def __init__(self, on_settle: Callable[[int], Awaitable[None]], settle_seconds: float):
        self._on_settle = on_settle
        self._settle_seconds = settle_seconds
        self._clicks = 0
        self._timer: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._encoder: Any = None

    def turn(self, clicks: int) -> None:
        self._clicks += clicks
        if self._timer:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(self._settle_seconds, self._settled)

    def _settled(self) -> None:
        self._timer = None
        clicks, self._clicks = self._clicks, 0
        if clicks:
            task = asyncio.create_task(self._apply(clicks))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _apply(self, clicks: int) -> None:
        try:
            await self._on_settle(clicks)
        except Exception:
            log.exception("knob turn failed")

    def listen(self) -> None:
        """Start reading the encoder. Pi only: needs gpiozero."""
        import gpiozero

        loop = asyncio.get_running_loop()
        # max_steps=0: no end stops. Callbacks run on gpiozero's own thread.
        self._encoder = gpiozero.RotaryEncoder(CLK_PIN, DT_PIN, max_steps=0)
        self._encoder.when_rotated_clockwise = lambda: loop.call_soon_threadsafe(self.turn, 1)
        self._encoder.when_rotated_counter_clockwise = lambda: loop.call_soon_threadsafe(
            self.turn, -1
        )

    async def close(self) -> None:
        if self._encoder is not None:
            self._encoder.close()
        if self._timer:
            self._timer.cancel()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


def open_knob(settings: Settings, on_settle: Callable[[int], Awaitable[None]]) -> Knob | None:
    if settings.knob == "none" or (settings.knob == "auto" and not on_pi()):
        return None
    knob = Knob(on_settle, settings.knob_settle_seconds)
    knob.listen()
    return knob
