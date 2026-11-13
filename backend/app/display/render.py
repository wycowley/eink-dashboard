"""Renders a screen and current state to a standalone HTML page.

Widget templates get `state` (values by state key), `width`, `height` and `now`.
Each widget sits in its own shadow root, so its CSS can't touch other widgets.
"""

from datetime import datetime
from html import escape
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

_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<title>{title}</title>
<style>
  html, body {{ margin: 0; padding: 0; }}
  body {{
    position: relative; width: {width}px; height: {height}px; overflow: hidden;
    background: #fff; color: #000; font-family: sans-serif; font-size: 16px;
  }}
  .placement {{ position: absolute; overflow: hidden; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""

_WIDGET_STYLE = (
    "<style>:host { display: block; box-sizing: border-box; } "
    "* { box-sizing: border-box; }</style>"
)

_ERROR_STYLE = (
    "height:100%;padding:6px;border:2px dashed #000;font:12px monospace;overflow:hidden"
)


def render_widget(widget: Widget, state: dict[str, Any], width: int, height: int) -> str:
    """The widget's HTML, or an error box if its template fails."""
    try:
        return _env.from_string(widget.template).render(
            state=state, width=width, height=height, now=datetime.now()
        )
    except Exception as exc:
        message = escape(f"{widget.name}: {type(exc).__name__}: {exc}")
        return f'<div style="{_ERROR_STYLE}">{message}</div>'


def _placement_html(placement: Placement, widget: Widget, state: dict[str, Any]) -> str:
    content = render_widget(widget, state, placement.w, placement.h)
    style = (
        f"left:{placement.x}px;top:{placement.y}px;"
        f"width:{placement.w}px;height:{placement.h}px;z-index:{placement.z}"
    )
    return (
        f'<div class="placement" data-placement="{escape(placement.id)}" style="{style}">'
        f'<template shadowrootmode="open">{_WIDGET_STYLE}{content}</template></div>'
    )


def render_page(screen: Screen, widgets: dict[str, Widget], state: dict[str, Any]) -> str:
    body = "\n".join(
        _placement_html(placement, widgets[placement.widget_id], state)
        for placement in screen.placements
        if placement.widget_id in widgets and holds(placement.when, state)
    )
    return _PAGE.format(
        title=escape(screen.name), csp=_CSP, width=PANEL_WIDTH, height=PANEL_HEIGHT, body=body
    )


async def render_screen(db: Database, screen: Screen) -> str:
    widgets = await widget_repo.get_many(db, [p.widget_id for p in screen.placements])
    state = {entry.key: entry.value for entry in await state_repo.list_all(db)}
    return render_page(screen, widgets, state)
