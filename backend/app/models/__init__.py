"""Pydantic schemas for every artifact."""

from .automation import (
    Automation,
    AutomationCreate,
    IntervalSchedule,
    ManualSchedule,
    OnChangeSchedule,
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
    "BuiltinToolConfig",
    "Connection",
    "ConnectionCreate",
    "ConnectionStatus",
    "HttpToolConfig",
    "IntervalSchedule",
    "ManualSchedule",
    "Namespace",
    "NamespaceCreate",
    "OnChangeSchedule",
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
