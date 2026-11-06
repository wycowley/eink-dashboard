"""Pydantic schemas: the source of truth for every artifact's shape.

The same schemas define what `db/` stores, what `api/` validates, and the
structured output agents must produce. Imports nothing from the app except
constants in `app.config`.
"""

from .automation import (
    Automation,
    AutomationCreate,
    AutomationStep,
    IntervalSchedule,
    ManualSchedule,
    Schedule,
)
from .connection import Connection, ConnectionCreate, ConnectionStatus
from .namespace import Namespace, NamespaceCreate
from .placement import Placement, PlacementCreate, PlacementUpdate
from .screen import Screen, ScreenCreate, ScreenRules, ScreenUpdate
from .state import StateCondition, StateEntry
from .tool import BuiltinToolConfig, HttpToolConfig, Tool, ToolCreate, ToolKind
from .widget import Widget, WidgetCreate

__all__ = [
    "Automation",
    "AutomationCreate",
    "AutomationStep",
    "BuiltinToolConfig",
    "Connection",
    "ConnectionCreate",
    "ConnectionStatus",
    "HttpToolConfig",
    "IntervalSchedule",
    "ManualSchedule",
    "Namespace",
    "NamespaceCreate",
    "Placement",
    "PlacementCreate",
    "PlacementUpdate",
    "Schedule",
    "Screen",
    "ScreenCreate",
    "ScreenRules",
    "ScreenUpdate",
    "StateCondition",
    "StateEntry",
    "Tool",
    "ToolCreate",
    "ToolKind",
    "Widget",
    "WidgetCreate",
]
