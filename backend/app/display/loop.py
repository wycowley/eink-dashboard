"""Keeps the panel showing the active screen. Runs as a task in the FastAPI process.

Wakes only when poked: by the scheduler each minute, and by explicit user actions.
Chromium is only started when the screen's HTML changed, or every RESCREENSHOT_EVERY
for images that change behind the same URL.
"""

import asyncio
import io
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from PIL import Image

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.db.database import Database
from app.models.display import PanelStatus

from .driver import Driver
from .refresh import Refresh, decide, full_due
from .render import render_screen
from .screenshot import take_screenshot
from .selection import Selector

log = logging.getLogger(__name__)

RESCREENSHOT_EVERY = timedelta(minutes=15)


class Display:
    """One per app (`app.state.display`), only when there's a panel."""

    def __init__(
        self,
        db: Database,
        selector: Selector,
        driver: Driver,
        *,
        full_refresh_every: timedelta = timedelta(hours=1),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.db = db
        self.selector = selector
        self.driver = driver
        self.full_refresh_every = full_refresh_every
        self.now = now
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
        self._wake.clear()
        force_full, self._force_full = self._force_full, False
        now = self.now()
        choice = await self.selector.active()
        html = ""
        if choice.screen:
            html = (await render_screen(self.db, choice.screen, choice.screens)).html
        key = (choice.screen.id if choice.screen else "", html)
        fresh = self._shot_at is not None and now - self._shot_at < RESCREENSHOT_EVERY
        due = full_due(self._partials_since_full, self._last_full_at, now, self.full_refresh_every)
        if key == self._shown_key and fresh and not force_full and not due:
            return None

        image = await self._frame(html)
        # Screen switched during the (slow) screenshot: skip straight to the new one.
        latest = await self.selector.active()
        if (latest.screen and latest.screen.id) != (choice.screen and choice.screen.id):
            self.poke(force_full)
            return None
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
                await asyncio.to_thread(self._push, refresh, image, self._shown)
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
        self._shown, self._shown_key, self._shot_at = image, key, now
        return refresh

    async def _frame(self, html: str) -> Image.Image:
        if not html:
            return Image.new("1", (PANEL_WIDTH, PANEL_HEIGHT), 1)
        png = await take_screenshot(html, levels=2)
        return Image.open(io.BytesIO(png)).convert("1")

    def _push(self, refresh: Refresh, image: Image.Image, prev: Image.Image | None) -> None:
        with self._driver_lock:
            if refresh.kind == "full" or prev is None:
                self.driver.full(image)
            else:
                self.driver.partial(image, prev, refresh.box)
            self.driver.sleep()

    async def close(self) -> None:
        def close() -> None:
            with self._driver_lock:
                self.driver.close()

        await asyncio.to_thread(close)
