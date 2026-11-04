"""Placements: one widget in a pixel box on a screen.

Stored in pixels on the panel. Any snapping grid is a frontend/agent concern,
so changing it never invalidates stored layouts.
"""

from pydantic import Field, model_validator

from app.config import PANEL_HEIGHT, PANEL_WIDTH

from .common import Model
from .state import StateCondition


class PlacementCreate(Model):
    """One widget in a pixel box on a screen."""

    widget_id: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    # Hidden (leaving an empty gap) unless this holds.
    when: StateCondition | None = None
    # Higher draws on top, e.g. a "new mail" banner over other widgets.
    z: int = 0

    @model_validator(mode="after")
    def _within_panel(self) -> "PlacementCreate":
        if self.x + self.w > PANEL_WIDTH or self.y + self.h > PANEL_HEIGHT:
            raise ValueError(
                f"placement ({self.x},{self.y},{self.w}x{self.h}) extends past the "
                f"{PANEL_WIDTH}x{PANEL_HEIGHT} panel"
            )
        return self


class Placement(PlacementCreate):
    id: str


class PlacementUpdate(Model):
    """A partial change, e.g. {x, y} after a drag or {w, h} after a resize.

    Only fields that are explicitly set are applied. The result is re-validated as
    a whole, so a resize that would push the box off the panel is rejected. Send
    `"when": null` to make a conditional placement always visible.
    """

    widget_id: str | None = None
    x: int | None = None
    y: int | None = None
    w: int | None = None
    h: int | None = None
    when: StateCondition | None = None
    z: int | None = None
