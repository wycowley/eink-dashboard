"""Pydantic schemas for every artifact."""

from .automation import (
    Automation,
    AutomationCreate,
    CronSchedule,
    IntervalSchedule,
    ManualSchedule,
    OnChangeSchedule,
    Schedule,
)
from .change import Change, ChangeEntity, ChangeKind, SkippedChange, UndoResult
from .display import DisplayScreen, DisplayStatus, PinRequest
from .connection import (
    Connection,
    ConnectionCreate,
    ConnectionStatus,
)
from .namespace import Namespace, NamespaceCreate
from .placement import Placement, PlacementCreate, PlacementUpdate
from .screen import Screen, ScreenCreate, ScreenOrder, ScreenRules, ScreenUpdate
from .state import StateCondition, StateEntry
from .thread import Thread, ThreadCreate, ThreadDetail, ThreadItem, Turn, TurnCreate, TurnStatus
from .tool import BuiltinToolConfig, CodeToolConfig, McpToolConfig, Tool, ToolCreate, ToolKind
from .approval import (
    Approval,
    AutomationReview,
    AutomationSnapshot,
    CodeLine,
    CodeReview,
    Review,
    TestedRequest,
    ToolTest,
    ToolReview,
    ToolSnapshot,
)
from .user_request import (
    ApprovalDetail,
    ApprovalRequest,
    RequestAnswer,
    RequestResult,
    SecretRequest,
    SignInRequest,
    UserRequest,
)
from .run import AutomationRun, RunTrigger
from .settings import QuietHours, QuietHoursStatus, TimezoneSetting, TimezoneStatus
from .usage import AutomationUsage, DayUsage, UsageSummary, UsageTotals
from .widget import Widget, WidgetCreate

__all__ = [
    "QuietHours",
    "QuietHoursStatus",
    "TimezoneSetting",
    "TimezoneStatus",
    "RunTrigger",
    "Approval",
    "AutomationReview",
    "AutomationSnapshot",
    "CodeLine",
    "CodeReview",
    "Review",
    "TestedRequest",
    "ToolTest",
    "ToolReview",
    "ToolSnapshot",
    "ApprovalDetail",
    "ApprovalRequest",
    "RequestAnswer",
    "RequestResult",
    "UserRequest",
    "Automation",
    "AutomationCreate",
    "AutomationRun",
    "AutomationUsage",
    "BuiltinToolConfig",
    "Change",
    "ChangeEntity",
    "ChangeKind",
    "Connection",
    "ConnectionCreate",
    "ConnectionStatus",
    "DayUsage",
    "DisplayScreen",
    "DisplayStatus",
    "CodeToolConfig",
    "CronSchedule",
    "McpToolConfig",
    "IntervalSchedule",
    "ManualSchedule",
    "Namespace",
    "NamespaceCreate",
    "OnChangeSchedule",
    "PinRequest",
    "Placement",
    "PlacementCreate",
    "PlacementUpdate",
    "Schedule",
    "Screen",
    "ScreenCreate",
    "ScreenOrder",
    "ScreenRules",
    "ScreenUpdate",
    "SecretRequest",
    "SignInRequest",
    "SkippedChange",
    "StateCondition",
    "StateEntry",
    "Thread",
    "ThreadCreate",
    "ThreadDetail",
    "ThreadItem",
    "Tool",
    "ToolCreate",
    "ToolKind",
    "Turn",
    "TurnCreate",
    "TurnStatus",
    "UndoResult",
    "UsageSummary",
    "UsageTotals",
    "Widget",
    "WidgetCreate",
]
