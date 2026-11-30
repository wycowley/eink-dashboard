"""Panel images of the enabled screens, kept in memory so switching to one is quick.

A frame is reused while its screen's HTML is unchanged, up to RECAPTURE_EVERY (for images
that change behind the same URL).
"""

import asyncio
import contextlib
import io
import logging
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import datetime, timedelta

from PIL import Image

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.db.database import Database

from .render import render_screen
from .screenshot import BrowserUnavailable, keep_browser, take_screenshot
from .selection import Choice, Selector

log = logging.getLogger(__name__)

RECAPTURE_EVERY = timedelta(minutes=15)


@dataclass(frozen=True)
class Frame:
    html: str
    image: Image.Image
    at: datetime


def is_fresh(captured_at: datetime, now: datetime) -> bool:
    return now - captured_at < RECAPTURE_EVERY


class Frames:
    def __init__(self, db: Database, selector: Selector, now: Callable[[], datetime]):
        self.db = db
        self.selector = selector
        self.now = now
        # Latest capture of each enabled screen, by screen id.
        self._frames: dict[str, Frame] = {}
        # Cleared while the active screen needs the panel; background captures wait for it.
        self._idle = asyncio.Event()
        self._idle.set()
        self._task: asyncio.Task[None] | None = None

    @contextlib.contextmanager
    def paused(self) -> Generator[None, None, None]:
        """No new background capture starts meanwhile."""
        self._idle.clear()
        try:
            yield
        finally:
            self._idle.set()

    async def active_html(self, choice: Choice) -> str:
        """Empty when there's no screen to show."""
        if choice.screen is None:
            return ""
        return (await render_screen(self.db, choice.screen, choice.screens)).html

    def cached(self, screen_id: str, html: str) -> Frame | None:
        frame = self._frames.get(screen_id)
        if frame and frame.html == html and is_fresh(frame.at, self.now()):
            return frame
        return None

    async def capture(self, screen_id: str, html: str) -> Frame:
        at = self.now()
        if not html:
            return Frame(html, Image.new("1", (PANEL_WIDTH, PANEL_HEIGHT), 1), at)
        png = await take_screenshot(html, levels=2)
        frame = Frame(html, Image.open(io.BytesIO(png)).convert("1"), at)
        self._frames[screen_id] = frame
        return frame

    def prepare_others(self) -> None:
        """Capture the other screens whose frame is out of date, in the background."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._prepare())

    async def prepared(self) -> None:
        """Wait for the background captures."""
        if self._task is not None:
            await self._task

    async def _prepare(self) -> None:
        tried: set[str] = set()
        try:
            stale = await self._next_stale(tried)
            if stale is None:
                return
            async with keep_browser():
                while stale is not None:
                    screen_id, html = stale
                    tried.add(screen_id)
                    # The active screen goes first.
                    await self._idle.wait()
                    try:
                        await self.capture(screen_id, html)
                    except BrowserUnavailable:
                        raise
                    except Exception:
                        log.exception("couldn't prepare screen %s", screen_id)
                    stale = await self._next_stale(tried)
        except Exception:
            log.exception("couldn't prepare the other screens")

    async def _next_stale(self, tried: set[str]) -> tuple[str, str] | None:
        """The nearest screen in knob order whose frame is out of date."""
        choice = await self.selector.active()
        screens = choice.screens
        ids = [s.id for s in screens]
        self._frames = {id_: f for id_, f in self._frames.items() if id_ in ids}
        if choice.screen is None:
            return None
        here, count = ids.index(choice.screen.id), len(ids)
        by_distance = sorted(range(1, count), key=lambda d: min(d, count - d))
        for screen in (screens[(here + d) % count] for d in by_distance):
            if screen.id in tried:
                continue
            html = (await render_screen(self.db, screen, screens)).html
            if self.cached(screen.id, html) is None:
                return screen.id, html
        return None

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
