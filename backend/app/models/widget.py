"""Widgets: small reusable templates that screens place on the panel.

A widget's template is a sandboxed Jinja2 HTML fragment. It is rendered with
`state` (the dashboard state snapshot) plus `width` and `height` (the pixel size
of the box it was placed in), so one widget can adapt to different placements.
Inline CSS only, no JavaScript, no external assets.
"""

from pydantic import Field

from .common import Model, Stored


class WidgetCreate(Model):
    name: str
    description: str = ""
    template: str
    # Size the editor uses when the widget is first dropped onto a screen.
    default_w: int = Field(default=200, gt=0)
    default_h: int = Field(default=120, gt=0)


class Widget(WidgetCreate, Stored):
    pass
