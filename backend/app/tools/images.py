"""Images travel through tools and state as `data:` URLs, which a widget can use as an
`<img src>` directly. Models never see their bytes: `hide_images` swaps them for a note."""

import base64
import binascii
import re
from typing import Any

UNSEEN = (
    "you can't see images or pass them to other tools; an automation must write this output "
    "to state, then another (on_change) can use it from there"
)

_DATA_URL = re.compile(r"data:(image/[\w.+-]+);base64,(.*)", re.DOTALL)


def data_url(mime_type: str, data: bytes | str) -> str:
    """`data` is raw bytes or already base64."""
    if isinstance(data, bytes):
        data = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{data}"


def parse_data_url(text: str) -> tuple[str, bytes] | None:
    """(mime type, bytes) of an image data URL, or None if `text` isn't one."""
    match = _DATA_URL.fullmatch(text.strip())
    if not match:
        return None
    try:
        return match[1], base64.b64decode(match[2], validate=True)
    except (binascii.Error, ValueError):
        return None


def _note(text: str) -> str:
    mime = text[5 : text.find(";")] if ";" in text[:60] else "image"
    size = len(text) * 3 // 4 // 1000
    return f"[{mime}, about {size} KB, not shown: {UNSEEN}]"


def hide_images(value: Any) -> Any:
    """`value` with every image data URL replaced by a short note."""
    if isinstance(value, str):
        return _note(value) if value.startswith("data:image/") else value
    if isinstance(value, dict):
        return {k: hide_images(v) for k, v in value.items()}
    if isinstance(value, list):
        return [hide_images(v) for v in value]
    return value
