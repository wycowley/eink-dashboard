"""Screens: a full-panel canvas of placed widgets (see `placement.py`)."""

from pydantic import Field

from .common import Model, Stored
from .placement import Placement, PlacementCreate
from .state import StateCondition


class ScreenRules(Model):
    """When a screen is eligible to show. Empty rules = always eligible."""

    # 0 = Monday ... 6 = Sunday. None = every day.
    days_of_week: list[int] | None = None
    when: StateCondition | None = None


class ScreenFields(Model):
    name: str
    description: str = ""
    rules: ScreenRules = Field(default_factory=ScreenRules)
    # Higher wins when several screens are eligible (e.g. a full-screen alert over the default).
    priority: int = 0
    enabled: bool = True


class ScreenCreate(ScreenFields):
    # Initial layout. After creation, edit placements individually (or replace them all).
    placements: list[PlacementCreate] = Field(default_factory=list)


class ScreenUpdate(Model):
    """A partial change to a screen's own fields. Never touches placements."""

    name: str | None = None
    description: str | None = None
    rules: ScreenRules | None = None
    priority: int | None = None
    enabled: bool | None = None


class Screen(ScreenFields, Stored):
    # Ordered by z (draw order), then creation.
    placements: list[Placement] = Field(default_factory=list)
