"""Keeps the panel showing the active screen. Runs as a task in the FastAPI process.

Wakes only when poked: by the scheduler each minute, and by explicit user actions.
The images come from `Frames`, which also prepares the other screens once the active one
is on the panel.
"""

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from PIL import Image

from app.db.database import Database
from app.models.display import PanelStatus

from .driver import Driver
from .frames import Frames, is_fresh
from .refresh import Refresh, decide, full_due
from .selection import Selector

log = logging.getLogger(__name__)

# The panel sleeps after this long without a refresh. Going to sleep takes 2 s, which the
# next refresh would have to wait for.
SLEEP_AFTER_SECONDS = 5.0


class Display:
    """One per app (`app.state.display`), only when there's a panel."""

    def __init__(
        self,
        db: Database,
        selector: Selector,
        driver: Driver,
        *,
        full_refresh_every: timedelta = timedelta(hours=1),
        sleep_after: float = SLEEP_AFTER_SECONDS,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.selector = selector
        self.driver = driver
        self.full_refresh_every = full_refresh_every
        self.sleep_after = sleep_after
        self.now = now
        self.frames = Frames(db, selector, now)
        self._sleep_task: asyncio.Task[None] | None = None
        self._awake = False
        self._wake = asyncio.Event()
        self._force_full = False
        # What the panel shows; None when unknown (boot, or a failed refresh).
        self._shown: Image.Image | None = None
        self._shown_key: tuple[str, str] | None = None
        self._shot_at: datetime | None = None
        self._partials_since_full = 0
        self._last_refresh_at: datetime | None = None
        self._last_full_at: datetime | None = None
        self._last_kind: str | None = None
        self._error: str | None = None
        # Held while the driver runs, so close() never interrupts a refresh.
        self._driver_lock = threading.Lock()

    def poke(self, full: bool = False) -> None:
        """Update now instead of waiting. `full` also clears ghosting."""
        self._force_full |= full
        self._wake.set()

    def status(self) -> PanelStatus:
        return PanelStatus(
            driver=self.driver.name,
            last_refresh_at=self._last_refresh_at,
            last_refresh_kind=self._last_kind,
            partials_since_full=self._partials_since_full,
            error=self._error,
        )

    async def run(self) -> None:
        log.info("display loop started (%s)", self.driver.name)
        while True:
            try:
                await self.update()
                self._error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("display update failed")
                self._error = str(exc) or type(exc).__name__
            await self._wake.wait()

    async def update(self) -> Refresh | None:
        with self.frames.paused():
            refresh = await self._update()
            self.frames.prepare_others()
            return refresh

    async def _update(self) -> Refresh | None:
        self._wake.clear()
        force_full, self._force_full = self._force_full, False
        now = self.now()
        choice = await self.selector.active()
        html = await self.frames.active_html(choice)
        key = (choice.screen.id if choice.screen else "", html)
        fresh = self._shot_at is not None and is_fresh(self._shot_at, now)
        due = full_due(self._partials_since_full, self._last_full_at, now, self.full_refresh_every)
        if key == self._shown_key and fresh and not force_full and not due:
            return None

        frame = None if force_full else self.frames.cached(key[0], html)
        if frame is None:
            # Now, so it shares the Chromium this capture starts.
            self.frames.prepare_others()
            frame = await self.frames.capture(key[0], html)
            # Screen switched during the (slow) screenshot: skip straight to the new one.
            latest = await self.selector.active()
            if (latest.screen and latest.screen.id) != (choice.screen and choice.screen.id):
                self.poke(force_full)
                return None
        image = frame.image
        refresh = decide(
            self._shown,
            image,
            partials_since_full=self._partials_since_full,
            last_full_at=self._last_full_at,
            last_refresh_at=self._last_refresh_at,
            now=now,
            full_every=self.full_refresh_every,
            force_full=force_full,
        )
        if refresh is not None:
            try:
                await self._refresh_panel(refresh, image)
            except BaseException:
                self._shown = self._shown_key = None
                raise
            if refresh.kind == "full":
                self._partials_since_full, self._last_full_at = 0, now
            else:
                self._partials_since_full += 1
            self._last_refresh_at = now
            self._last_kind = refresh.kind
            log.info("display: %s refresh of %s", refresh.kind, refresh.box)
        self._shown, self._shown_key, self._shot_at = image, key, frame.at
        return refresh

    async def _refresh_panel(self, refresh: Refresh, image: Image.Image) -> None:
        if self._sleep_task:
            self._sleep_task.cancel()
        await asyncio.to_thread(self._push, refresh, image, self._shown)
        self._sleep_task = asyncio.create_task(self._sleep_later())

    async def _sleep_later(self) -> None:
        await asyncio.sleep(self.sleep_after)
        try:
            await asyncio.to_thread(self._sleep)
        except Exception as exc:
            log.exception("e-ink panel didn't sleep")
            self._error = str(exc) or type(exc).__name__
            self._shown = self._shown_key = None

    def _sleep(self) -> None:
        with self._driver_lock:
            if self._awake:
                self._awake = False
                self.driver.sleep()

    def _push(self, refresh: Refresh, image: Image.Image, prev: Image.Image | None) -> None:
        with self._driver_lock:
            self._awake = True
            if refresh.kind == "full" or prev is None:
                self.driver.full(image)
            else:
                self.driver.partial(image, prev, refresh.box)

    async def close(self) -> None:
        await self.frames.close()
        if self._sleep_task is not None:
            self._sleep_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sleep_task

        def close() -> None:
            try:
                self._sleep()
            except Exception:
                log.exception("e-ink panel didn't sleep")
            with self._driver_lock:
                self.driver.close()

        await asyncio.to_thread(close)
