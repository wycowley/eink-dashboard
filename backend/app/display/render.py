"""Renders a screen and current state to a standalone HTML page.

Widget templates get `state` (values by state key), `width`, `height` and `now`.
Each widget sits in its own shadow root, so its CSS can't touch other widgets.
"""

import base64
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from jinja2 import ChainableUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.db import state as state_repo
from app.db import widgets as widget_repo
from app.db.database import Database
from app.models import Placement, Screen, Widget

from .conditions import holds

# Missing state renders as nothing instead of failing the widget.
_env = SandboxedEnvironment(autoescape=True, undefined=ChainableUndefined)

# No scripts; the only network access is https images.
_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src https: data:; font-src data:"

_FONTS_DIR = Path(__file__).parent / "fonts"


def _font_face(family: str, file: str, weights: str) -> str:
    data = base64.b64encode((_FONTS_DIR / file).read_bytes()).decode()
    return (
        f"@font-face {{ font-family: '{family}'; font-style: normal; font-weight: {weights}; "
        f"src: url(data:font/woff2;base64,{data}) format('woff2'); }}"
    )


# Embedded so renders never need the network. Latin subset only.
_FONT_FACES = "\n".join(
    [
        _font_face("Plus Jakarta Sans", "plus-jakarta-sans.woff2", "200 800"),
        _font_face("EB Garamond", "eb-garamond.woff2", "400 800"),
    ]
).replace("{", "{{").replace("}", "}}")

_PAGE = (
    """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<title>{title}</title>
<style>
"""
    + _FONT_FACES
    + """
  :root {{
    --font-body: 'Plus Jakarta Sans', sans-serif;
    --font-title: 'EB Garamond', serif;
  }}
  html, body {{ margin: 0; padding: 0; }}
  body {{
    position: relative; width: {width}px; height: {height}px; overflow: hidden;
    background: #fff; color: #000; font-family: var(--font-body); font-size: 16px;
  }}
  .placement {{ position: absolute; overflow: hidden; }}
  .screen-dots {{
    position: absolute; bottom: 2px; left: 50%; transform: translateX(-50%);
    z-index: 2147483647; display: flex; gap: 8px; padding: 3px 8px;
    border-radius: 8px; background: #fff;
  }}
  .screen-dots i {{
    box-sizing: border-box; width: 10px; height: 10px;
    border: 2px solid #000; border-radius: 50%;
  }}
  .screen-dots i.active {{ background: #000; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""
)

_WIDGET_STYLE = (
    "<style>:host { display: block; box-sizing: border-box; } "
    "* { box-sizing: border-box; }</style>"
)

_ERROR_STYLE = (
    "height:100%;padding:6px;border:2px dashed #000;font:12px monospace;overflow:hidden"
)


class _RecordingState(dict):
    """State values that remember which keys a template asked for."""

    def __init__(self, values: dict[str, Any]):
        super().__init__(values)
        self.reads: list[str] = []

    def _note(self, key: Any) -> None:
        if key not in self.reads:
            self.reads.append(key)

    def __getitem__(self, key: Any) -> Any:
        self._note(key)
        return super().__getitem__(key)

    def get(self, key: Any, default: Any = None) -> Any:
        self._note(key)
        return super().get(key, default)

    def __contains__(self, key: Any) -> bool:
        self._note(key)
        return super().__contains__(key)


@dataclass(frozen=True)
class RenderedWidget:
    # An error box if the template failed.
    html: str
    error: str | None = None
    # State keys the template read.
    reads: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RenderedScreen:
    html: str
    state: dict[str, Any]
    # By placement id; placements hidden by their condition are absent.
    widgets: dict[str, RenderedWidget]


def render_widget(widget: Widget, state: dict[str, Any], width: int, height: int) -> RenderedWidget:
    recording = _RecordingState(state)
    try:
        html = _env.from_string(widget.template).render(
            state=recording, width=width, height=height, now=datetime.now()
        )
        return RenderedWidget(html, reads=recording.reads)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        box = f'<div style="{_ERROR_STYLE}">{escape(f"{widget.name}: {error}")}</div>'
        return RenderedWidget(box, error=error, reads=recording.reads)


def _placement_html(placement: Placement, content: str) -> str:
    style = (
        f"left:{placement.x}px;top:{placement.y}px;"
        f"width:{placement.w}px;height:{placement.h}px;z-index:{placement.z}"
    )
    return (
        f'<div class="placement" data-placement="{escape(placement.id)}" style="{style}">'
        f'<template shadowrootmode="open">{_WIDGET_STYLE}{content}</template></div>'
    )


def _dots_html(active: int, count: int) -> str:
    dots = "".join(f'<i{" class=active" if i == active else ""}></i>' for i in range(count))
    return f'<div class="screen-dots">{dots}</div>'


def render_page(
    screen: Screen,
    widgets: dict[str, Widget],
    state: dict[str, Any],
    screens: list[Screen] | None = None,
) -> RenderedScreen:
    """With more than one of `screens`, dots at the bottom show which one this is."""
    rendered = {
        p.id: render_widget(widgets[p.widget_id], state, p.w, p.h)
        for p in screen.placements
        if p.widget_id in widgets and holds(p.when, state)
    }
    body = "\n".join(
        _placement_html(p, rendered[p.id].html) for p in screen.placements if p.id in rendered
    )
    ids = [s.id for s in screens or []]
    if len(ids) > 1 and screen.id in ids:
        body += "\n" + _dots_html(ids.index(screen.id), len(ids))
    html = _PAGE.format(
        title=escape(screen.name), csp=_CSP, width=PANEL_WIDTH, height=PANEL_HEIGHT, body=body
    )
    return RenderedScreen(html=html, state=state, widgets=rendered)


def render_widget_page(widget: Widget, state: dict[str, Any], width: int, height: int) -> str:
    """One widget alone on a page its own size, for previews in the web app."""
    content = render_widget(widget, state, width, height).html
    body = (
        f'<div class="placement" style="left:0;top:0;width:{width}px;height:{height}px">'
        f'<template shadowrootmode="open">{_WIDGET_STYLE}{content}</template></div>'
    )
    return _PAGE.format(
        title=escape(widget.name), csp=_CSP, width=width, height=height, body=body
    )


async def render_screen(
    db: Database, screen: Screen, screens: list[Screen] | None = None
) -> RenderedScreen:
    widgets = await widget_repo.get_many(db, [p.widget_id for p in screen.placements])
    state = {entry.key: entry.value for entry in await state_repo.list_all(db)}
    return render_page(screen, widgets, state, screens)
