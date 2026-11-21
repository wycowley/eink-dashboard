"""Picks the refresh for a new frame: full, partial (only the changed box), or none.

Partials don't flash but leave ghosting, so a full refresh clears it on every
`full_every` boundary of local time (e.g. on the hour), if there were partials since.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from PIL import Image, ImageChops

# Waveshare: refresh at least once every 24 hours.
MAX_IDLE = timedelta(hours=24)

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Refresh:
    kind: Literal["full", "partial"]
    # left, top, right, bottom; left and right are multiples of 8 (one byte of pixels).
    box: Box


def byte_aligned(box: Box, width: int) -> Box:
    left, top, right, bottom = box
    return (left // 8 * 8, top, min(width, -(-right // 8) * 8), bottom)


def _period(at: datetime, every: timedelta) -> tuple:
    """Which `every`-long slice of its local day `at` falls in."""
    local = at.astimezone()
    since_midnight = timedelta(hours=local.hour, minutes=local.minute, seconds=local.second)
    return (local.date(), since_midnight // every)


def full_due(
    partials_since_full: int, last_full_at: datetime | None, now: datetime, every: timedelta
) -> bool:
    """A clock boundary has passed since the last full refresh, and partials left ghosting."""
    if partials_since_full == 0 or last_full_at is None:
        return False
    return _period(now, every) != _period(last_full_at, every)


def decide(
    prev: Image.Image | None,
    new: Image.Image,
    *,
    partials_since_full: int,
    last_full_at: datetime | None,
    last_refresh_at: datetime | None,
    now: datetime,
    full_every: timedelta = timedelta(hours=1),
    force_full: bool = False,
) -> Refresh | None:
    whole = (0, 0, *new.size)
    if prev is None or force_full or full_due(partials_since_full, last_full_at, now, full_every):
        return Refresh("full", whole)
    changed = ImageChops.difference(prev.convert("L"), new.convert("L")).getbbox()
    if changed is None:
        if last_refresh_at is not None and now - last_refresh_at >= MAX_IDLE:
            return Refresh("full", whole)
        return None
    return Refresh("partial", byte_aligned(changed, new.width))
