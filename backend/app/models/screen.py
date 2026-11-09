from pydantic import Field

from .common import Model, Stored
from .placement import Placement, PlacementCreate
from .state import StateCondition


class ScreenRules(Model):
    """Empty rules = always eligible."""

    # 0 = Monday. None = every day.
    days_of_week: list[int] | None = None
    when: StateCondition | None = None


class ScreenFields(Model):
    name: str
    description: str = ""
    rules: ScreenRules = Field(default_factory=ScreenRules)
    # Higher wins when several screens are eligible.
    priority: int = 0
    enabled: bool = True


class ScreenCreate(ScreenFields):
    placements: list[PlacementCreate] = Field(default_factory=list)


class ScreenUpdate(Model):
    """Never touches placements."""

    name: str | None = None
    description: str | None = None
    rules: ScreenRules | None = None
    priority: int | None = None
    enabled: bool | None = None


class Screen(ScreenFields, Stored):
    # Ordered by z, then creation.
    placements: list[Placement] = Field(default_factory=list)
