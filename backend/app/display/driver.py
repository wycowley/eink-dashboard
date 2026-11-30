"""Panel drivers. Methods block (SPI, busy waits), so call them from a thread."""

import logging
import sys
from pathlib import Path
from typing import Protocol

from PIL import Image

from app.config import Settings

from .refresh import Box

log = logging.getLogger(__name__)

SPI_DEVICE = Path("/dev/spidev0.0")


class Driver(Protocol):
    name: str

    def full(self, image: Image.Image) -> None: ...

    def partial(self, image: Image.Image, prev: Image.Image, box: Box) -> None: ...

    def sleep(self) -> None: ...

    def close(self) -> None: ...


class MockDriver:
    """Writes each frame to a PNG, for trying the display loop off the Pi."""

    name = "mock"

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def full(self, image: Image.Image) -> None:
        image.save(self.path)
        log.info("mock panel: full refresh")

    def partial(self, image: Image.Image, prev: Image.Image, box: Box) -> None:
        image.save(self.path)
        log.info("mock panel: partial refresh of %s", box)

    def sleep(self) -> None:
        pass

    def close(self) -> None:
        pass


def on_pi() -> bool:
    return sys.platform == "linux" and SPI_DEVICE.exists()


def open_driver(settings: Settings) -> Driver | None:
    """None when there's no panel to drive; then the display loop doesn't run."""
    choice = settings.display_driver
    if choice == "auto":
        choice = "epd7in5_v2" if on_pi() else "none"
    if choice == "mock":
        return MockDriver(settings.data_dir / "display.png")
    if choice == "epd7in5_v2":
        from .epd7in5_v2 import EPD7in5V2

        return EPD7in5V2()
    return None
