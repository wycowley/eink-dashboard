"""Waveshare 7.5" e-Paper V2 (800x480, UC8179). Pi only: needs spidev and gpiozero.

Command sequences follow Waveshare's epd7in5_V2.py. Pins: docs/HARDWARE.md.
"""

import logging
import time

from PIL import Image

from app.config import PANEL_HEIGHT, PANEL_WIDTH

from .refresh import Box

log = logging.getLogger(__name__)

RST_PIN, DC_PIN, BUSY_PIN, PWR_PIN = 17, 25, 24, 18
SPI_BUS, SPI_DEVICE, SPI_HZ = 0, 0, 4_000_000
BUSY_TIMEOUT_SECONDS = 30.0

_INVERT = bytes(255 - i for i in range(256))


class PanelTimeout(RuntimeError):
    """The panel stayed busy too long: unplugged, or the wrong panel."""


def _bits(image: Image.Image, box: Box) -> bytes:
    """Packed 1-bit rows, PIL polarity (1 = white)."""
    return image.convert("1").crop(box).tobytes()


class EPD7in5V2:
    name = "epd7in5_v2"

    def __init__(self):
        import gpiozero
        import spidev

        self._rst = gpiozero.DigitalOutputDevice(RST_PIN)
        self._dc = gpiozero.DigitalOutputDevice(DC_PIN)
        self._pwr = gpiozero.DigitalOutputDevice(PWR_PIN)
        self._busy = gpiozero.DigitalInputDevice(BUSY_PIN, pull_up=False)
        self._pwr.on()
        # CS is the SPI driver's hardware CE0.
        self._spi = spidev.SpiDev()
        self._spi.open(SPI_BUS, SPI_DEVICE)
        self._spi.max_speed_hz = SPI_HZ
        self._spi.mode = 0

    def _command(self, command: int, *data: int) -> None:
        self._dc.off()
        self._spi.writebytes([command])
        if data:
            self._data(bytes(data))

    def _data(self, data: bytes) -> None:
        self._dc.on()
        self._spi.writebytes2(data)

    def _wait(self) -> None:
        deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
        self._command(0x71)
        while self._busy.value == 0:
            if time.monotonic() > deadline:
                raise PanelTimeout(f"e-ink panel busy for over {BUSY_TIMEOUT_SECONDS:g}s")
            time.sleep(0.01)
            self._command(0x71)
        time.sleep(0.02)

    def _reset(self) -> None:
        for value, ms in ((1, 20), (0, 2), (1, 20)):
            self._rst.value = value
            time.sleep(ms / 1000)

    def _power_on(self) -> None:
        self._command(0x04)
        time.sleep(0.1)
        self._wait()

    def _refresh(self) -> None:
        self._command(0x12)
        time.sleep(0.1)
        self._wait()

    def full(self, image: Image.Image) -> None:
        self._reset()
        self._command(0x06, 0x17, 0x17, 0x28, 0x17)  # booster soft start
        self._command(0x01, 0x07, 0x07, 0x28, 0x17)  # power setting
        self._power_on()
        self._command(0x00, 0x1F)  # panel setting: KW mode, LUT from OTP
        self._command(0x61, 0x03, 0x20, 0x01, 0xE0)  # 800 x 480
        self._command(0x15, 0x00)
        self._command(0x50, 0x10, 0x07)
        self._command(0x60, 0x22)

        frame = _bits(image, (0, 0, PANEL_WIDTH, PANEL_HEIGHT))
        self._command(0x10)
        self._data(frame)
        self._command(0x13)
        self._data(frame.translate(_INVERT))
        self._refresh()

    def partial(self, image: Image.Image, prev: Image.Image, box: Box) -> None:
        left, top, right, bottom = box
        self._reset()
        self._command(0x00, 0x1F)
        self._power_on()
        self._command(0xE0, 0x02)  # cascade setting: use the temperature below
        self._command(0xE5, 0x6E)  # force temperature: selects the partial waveform

        self._command(0x50, 0xA9, 0x07)  # NEW → OLD copy after refresh
        self._command(0x91)  # partial in
        self._command(
            0x90,
            left >> 8, left & 0xFF, (right - 1) >> 8, (right - 1) & 0xFF,
            top >> 8, top & 0xFF, (bottom - 1) >> 8, (bottom - 1) & 0xFF,
            0x01,
        )
        # OLD is written too, since deep sleep doesn't keep the panel's RAM.
        self._command(0x10)
        self._data(_bits(prev, box))
        self._command(0x13)
        self._data(_bits(image, box))
        self._refresh()

    def sleep(self) -> None:
        self._command(0x50, 0xF7)
        self._command(0x02)  # power off
        self._wait()
        self._command(0x07, 0xA5)  # deep sleep
        time.sleep(2)

    def close(self) -> None:
        self._spi.close()
        self._pwr.off()
        for pin in (self._rst, self._dc, self._pwr, self._busy):
            pin.close()
