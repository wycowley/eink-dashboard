"""Picks the refresh for a new frame: full, partial (only the changed box), or none.

Partials don't flash but leave ghosting, so a full refresh clears it every `max_partials`.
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


def decide(
    prev: Image.Image | None,
    new: Image.Image,
    *,
    partials_since_full: int,
    last_refresh_at: datetime | None,
    now: datetime,
    force_full: bool = False,
    max_partials: int = 60,
) -> Refresh | None:
    whole = (0, 0, *new.size)
    if prev is None or force_full:
        return Refresh("full", whole)
    changed = ImageChops.difference(prev.convert("L"), new.convert("L")).getbbox()
    if changed is None:
        if last_refresh_at is not None and now - last_refresh_at >= MAX_IDLE:
            return Refresh("full", whole)
        return None
    if partials_since_full >= max_partials:
        return Refresh("full", whole)
    return Refresh("partial", byte_aligned(changed, new.width))
