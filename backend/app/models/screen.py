from pydantic import Field, model_validator

from .common import Model, Stored
from .placement import Placement, PlacementCreate
from .state import StateCondition


class ScreenRules(Model):
    # While true, the screen takes over the display. None = never triggered.
    when: StateCondition | None = None


class ScreenFields(Model):
    name: str
    description: str = ""
    rules: ScreenRules = Field(default_factory=ScreenRules)
    # Higher comes first: the knob order, and the top one is home.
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


class ScreenOrder(Model):
    """Every listed screen is moved: `enabled` top to bottom in knob order, then
    `disabled`. Screens left out are untouched."""

    enabled: list[str] = Field(default_factory=list)
    disabled: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_repeats(self) -> "ScreenOrder":
        ids = self.enabled + self.disabled
        if len(set(ids)) != len(ids):
            raise ValueError("a screen is listed more than once")
        return self
