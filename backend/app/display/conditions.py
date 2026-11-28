"""Evaluating a `StateCondition` against current state values."""

from datetime import UTC, datetime
from typing import Any

from app.models import StateCondition
from app.models.state import parse_duration

_MISSING = object()


def _lookup(state: dict[str, Any], key: str, path: str | None) -> Any:
    value = state.get(key, _MISSING)
    for part in (path.split(".") if path else []):
        if isinstance(value, dict):
            value = value.get(part, _MISSING)
        elif isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        else:
            return _MISSING
    return value


def _as_time(value: Any) -> datetime | None:
    """ISO 8601 (naive means local) or unix seconds."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value, UTC)
        if isinstance(value, str):
            at = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return at if at.tzinfo else at.astimezone()
    except (ValueError, OverflowError, OSError):
        pass
    return None


def holds(condition: StateCondition | None, state: dict[str, Any], now: datetime | None = None) -> bool:
    """No condition always holds. A missing key or path only satisfies `ne`."""
    if condition is None:
        return True
    found = _lookup(state, condition.key, condition.path)
    exists = found is not _MISSING
    value = found if exists else None
    match condition.op:
        case "exists":
            return exists
        case "truthy":
            return bool(value)
        case "eq":
            return exists and value == condition.value
        case "ne":
            return not exists or value != condition.value
        case "within" | "older_than":
            at = _as_time(value)
            if at is None:
                return False
            age = (now or datetime.now(UTC)) - at
            limit = parse_duration(condition.value)
            return age <= limit if condition.op == "within" else age > limit
    try:
        return value > condition.value if condition.op == "gt" else value < condition.value
    except TypeError:
        return False
