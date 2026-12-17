"""Turns a rendered page into the image the panel shows: 2 or 4 gray levels.

One Chromium at most, started when first needed and closed when nothing uses it.
"""

import asyncio
import io
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from PIL import Image
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import Browser, Page, Playwright, async_playwright

from app.config import PANEL_HEIGHT, PANEL_WIDTH

LOAD_TIMEOUT_MS = 10_000

# With 2 levels, darker than this is black. Above the midpoint so thin text keeps its weight.
_THRESHOLD = 150

# What each placement actually rendered: its visible text and content size.
_MEASURE = """
() => [...document.querySelectorAll('.placement')].map((box) => ({
  id: box.dataset.placement,
  text: [...(box.shadowRoot?.childNodes ?? [])]
    .map((node) =>
      node.nodeType === Node.TEXT_NODE ? node.textContent
        : node.tagName === 'STYLE' ? ''
        : node.innerText ?? node.textContent)
    .join(' '),
  width: box.scrollWidth,
  height: box.scrollHeight,
}))
"""

# Visible boxes of the page's images: [left, top, right, bottom].
_FIND_IMAGES = """
() => [...document.querySelectorAll('.placement')].flatMap((box) => {
  const b = box.getBoundingClientRect();
  return [...(box.shadowRoot?.querySelectorAll('img') ?? [])].map((img) => {
    const r = img.getBoundingClientRect();
    return [
      Math.max(r.left, b.left), Math.max(r.top, b.top),
      Math.min(r.right, b.right), Math.min(r.bottom, b.bottom),
    ];
  });
})
"""

class BrowserUnavailable(RuntimeError):
    """Chromium isn't installed or wouldn't start."""


@dataclass(frozen=True)
class Measured:
    text: str
    # Size of the content, which may be larger than the placement's box.
    width: int
    height: int


Box = tuple[int, int, int, int]


def to_panel_image(png: bytes, image_boxes: list[Box] = (), levels: int = 2) -> bytes:
    """Reduce to the panel's gray levels. Each pixel goes to its nearest level,
    so text stays sharp, except inside `image_boxes`, which are dithered so
    photos keep their shading."""
    gray = Image.open(io.BytesIO(png)).convert("L")
    step = 255 / (levels - 1)
    grays = [round(i * step) for i in range(levels)]
    if levels == 2:
        panel = gray.point(lambda v: 0 if v < _THRESHOLD else 255)
    else:
        panel = gray.point(lambda v: grays[round(v / step)])

    palette = Image.new("P", (1, 1))
    palette.putpalette([channel for g in grays for channel in (g, g, g)])
    for box in image_boxes:
        dithered = gray.crop(box).convert("RGB").quantize(
            palette=palette, dither=Image.Dither.FLOYDSTEINBERG
        )
        panel.paste(dithered.convert("L"), box)

    out = io.BytesIO()
    (panel.convert("1") if levels == 2 else panel).save(out, format="PNG")
    return out.getvalue()


def _whole_pixels(boxes: list[list[float]]) -> list[Box]:
    rounded = [tuple(round(v) for v in box) for box in boxes]
    return [b for b in rounded if b[2] > b[0] and b[3] > b[1]]


class _SharedBrowser:
    """Counts its users; the last one out closes Chromium."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._users = 0
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    @asynccontextmanager
    async def use(self) -> AsyncGenerator[Browser, None]:
        async with self._lock:
            if self._browser is None:
                await self._start()
            browser = self._browser
            self._users += 1
        try:
            yield browser
        finally:
            async with self._lock:
                self._users -= 1
                if self._users == 0:
                    await self._stop()

    async def _start(self) -> None:
        self._playwright = await async_playwright().start()
        try:
            self._browser = await self._playwright.chromium.launch()
        except PlaywrightError as exc:
            raise BrowserUnavailable(
                "Chromium couldn't start; install it with `playwright install chromium`"
            ) from exc
        finally:
            if self._browser is None:
                await self._stop()

    async def _stop(self) -> None:
        browser, self._browser = self._browser, None
        playwright, self._playwright = self._playwright, None
        try:
            if browser is not None:
                await browser.close()
        finally:
            await playwright.stop()


_shared = _SharedBrowser()


@asynccontextmanager
async def keep_browser() -> AsyncGenerator[None, None]:
    """Keeps Chromium running between several screenshots."""
    async with _shared.use():
        yield


@asynccontextmanager
async def _open(html: str) -> AsyncGenerator[Page, None]:
    async with _shared.use() as browser:
        page = await browser.new_page(
            viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT},
            # Chromium may have started before the timezone changed.
            timezone_id=os.environ.get("TZ", "").removeprefix(":") or None,
        )
        try:
            try:
                await page.set_content(html, wait_until="load", timeout=LOAD_TIMEOUT_MS)
            except PlaywrightTimeout:
                # A slow image: show the page without it.
                pass
            await page.evaluate("document.fonts.ready")
            yield page
        finally:
            await page.close()


async def take_screenshot(html: str, levels: int = 2) -> bytes:
    """The page as a panel-size PNG holding only the panel's gray levels."""
    async with _open(html) as page:
        image_boxes = _whole_pixels(await page.evaluate(_FIND_IMAGES))
        png = await page.screenshot(type="png")
    return await asyncio.to_thread(to_panel_image, png, image_boxes, levels)


async def measure(html: str) -> dict[str, Measured]:
    """What each placement rendered, by placement id."""
    async with _open(html) as page:
        found = await page.evaluate(_MEASURE)
    return {
        m["id"]: Measured(text=" ".join(m["text"].split()), width=m["width"], height=m["height"])
        for m in found
    }
