"""Fits a picture to a box on the panel and turns it black and white, so a widget can
show it as `<img src="...">` at its real size."""

import asyncio
import io
from typing import Any, Literal

import httpx2
from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError
from pydantic import Field

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.models.common import Model
from app.tools.base import register
from app.tools.images import data_url, parse_data_url
from app.tools.sandbox.connect import Blocked, Failed

from .download import Unreadable, download

MAX_IMAGE_BYTES = 10_000_000
# Decoded size; a 2GB Pi can't hold much more.
MAX_PIXELS = 40_000_000
# Darker than this is black. Same as the panel's own threshold.
THRESHOLD = 150
# Pixels lighter than this count as background when trimming.
TRIM_LIGHTNESS = 235
_HEADERS = {"User-Agent": "eink-dashboard/0.1 (image fetch)", "Accept": "image/*"}


class PanelImageError(Exception):
    pass


class PanelImageInput(Model):
    image: str | dict[str, Any] = Field(
        description=(
            "The picture: a data: URL, an http(s) URL, or a tool's whole output holding "
            '`image` or `images` (the first is used), usually from state: {"$state": "lucid.board"}.'
        ),
    )
    width: int = Field(default=PANEL_WIDTH, ge=8, le=PANEL_WIDTH, description="Box width in pixels.")
    height: int = Field(default=PANEL_HEIGHT, ge=8, le=PANEL_HEIGHT, description="Box height in pixels.")
    fit: Literal["contain", "cover"] = Field(
        default="contain",
        description="contain: show all of it, with white space around. cover: fill the box, cutting off edges.",
    )
    style: Literal["drawing", "photo"] = Field(
        default="drawing",
        description=(
            "drawing: sharp black and white, for diagrams, charts, text and screenshots. "
            "photo: dithered dots, for photos and shading."
        ),
    )
    trim: bool = Field(default=True, description="Cut off empty white margins first.")


class PanelImageOutput(Model):
    image: str = Field(description='PNG data: URL, exactly width × height. Use as <img src="...">.')
    width: int
    height: int


def _trimmed(gray: Image.Image) -> Image.Image:
    ink = gray.point(lambda v: 255 if v < TRIM_LIGHTNESS else 0)
    box = ink.getbbox()
    if box is None:
        return gray
    pad = max(4, round(max(gray.size) * 0.01))
    left, top, right, bottom = box
    return gray.crop(
        (max(0, left - pad), max(0, top - pad), min(gray.width, right + pad), min(gray.height, bottom + pad))
    )


def convert(raw: bytes, data: PanelImageInput) -> bytes:
    try:
        source = Image.open(io.BytesIO(raw))
    except UnidentifiedImageError:
        raise PanelImageError("that isn't an image this can read (PNG, JPEG, GIF or WebP)") from None
    if source.width * source.height > MAX_PIXELS:
        raise PanelImageError(f"the image is too big ({source.width}×{source.height})")
    # Transparent areas become white, not black.
    if source.mode in ("RGBA", "LA", "P"):
        source = source.convert("RGBA")
        white = Image.new("RGBA", source.size, "white")
        source = Image.alpha_composite(white, source)
    gray = ImageOps.exif_transpose(source).convert("L")
    if data.trim:
        gray = _trimmed(gray)

    size = (data.width, data.height)
    if data.fit == "cover":
        fitted = ImageOps.fit(gray, size, Image.Resampling.LANCZOS)
    else:
        fitted = Image.new("L", size, 255)
        inner = ImageOps.contain(gray, size, Image.Resampling.LANCZOS)
        fitted.paste(inner, ((size[0] - inner.width) // 2, (size[1] - inner.height) // 2))

    if data.style == "photo":
        panel = fitted.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    else:
        panel = fitted.point(lambda v: 0 if v < THRESHOLD else 255).convert("1", dither=Image.Dither.NONE)
    out = io.BytesIO()
    panel.save(out, format="PNG", optimize=True)
    return out.getvalue()


async def _fetch(address: str) -> bytes:
    async with httpx2.AsyncClient(
        timeout=15, follow_redirects=False, trust_env=False, headers=_HEADERS
    ) as client:
        try:
            return await download(client, address, MAX_IMAGE_BYTES)
        except (Unreadable, Blocked, Failed) as exc:
            raise PanelImageError(f"couldn't download the image: {exc}") from None
        except httpx2.HTTPError as exc:
            raise PanelImageError(f"couldn't download the image: {type(exc).__name__}") from None


def _pick(image: str | dict[str, Any]) -> str:
    if isinstance(image, str):
        return image
    found = image.get("image") or (image.get("images") or [None])[0]
    if not isinstance(found, str):
        raise PanelImageError("`image` has no `image` or `images` in it")
    return found


class PanelImageTool:
    name = "panel_image"

    async def run(self, inputs: dict, secrets: dict[str, str]) -> dict:
        data = PanelImageInput.model_validate(inputs)
        image = _pick(data.image)
        if image.startswith("[image/"):
            raise PanelImageError(
                "that is the note shown in place of an image, not the image. Run the tool that makes "
                'the image in an automation that writes to state, then give this {"$state": key}'
            )
        if image.startswith("data:"):
            parsed = parse_data_url(image)
            if parsed is None:
                raise PanelImageError("`image` is a data: URL but not a base64 image")
            raw = parsed[1]
        else:
            raw = await _fetch(image)
        if len(raw) > MAX_IMAGE_BYTES:
            raise PanelImageError(f"the image is larger than {MAX_IMAGE_BYTES // 1_000_000} MB")
        png = await asyncio.to_thread(convert, raw, data)
        return PanelImageOutput(
            image=data_url("image/png", png), width=data.width, height=data.height
        ).model_dump()


register(PanelImageTool())
