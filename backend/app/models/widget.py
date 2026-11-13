"""Widgets: sandboxed Jinja2 HTML templates rendered with `state`, `width` and `height`."""

from pydantic import Field

from .common import Model, Stored


class WidgetCreate(Model):
    name: str
    description: str = ""
    template: str
    # Size when first dropped onto a screen.
    default_w: int = Field(default=200, gt=0)
    default_h: int = Field(default=120, gt=0)


class WidgetPatch(Model):
    """Only the fields that are set change."""

    name: str | None = None
    description: str | None = None
    template: str | None = None
    default_w: int | None = None
    default_h: int | None = None


class Widget(WidgetCreate, Stored):
    pass
