"""Evaluating a `StateCondition` against current state values."""

from datetime import UTC, datetime
from typing import Any

from app.models import StateCondition
from app.models.state import parse_duration, parse_hhmm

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


def _current_minutes(state: dict[str, Any], now: datetime | None) -> int:
    hour, minute = state.get("time.hour"), state.get("time.minute")
    if (
        isinstance(hour, int)
        and not isinstance(hour, bool)
        and isinstance(minute, int)
        and not isinstance(minute, bool)
        and 0 <= hour <= 23
        and 0 <= minute <= 59
    ):
        return hour * 60 + minute
    local = now.astimezone() if (now and now.tzinfo) else (now or datetime.now().astimezone())
    return local.hour * 60 + local.minute


def holds(condition: StateCondition | None, state: dict[str, Any], now: datetime | None = None) -> bool:
    """No condition always holds. A missing key or path only satisfies `ne`."""
    if condition is None:
        return True
    if condition.all is not None:
        return all(holds(c, state, now) for c in condition.all)
    if condition.any is not None:
        return any(holds(c, state, now) for c in condition.any)
    if condition.not_ is not None:
        return not holds(condition.not_, state, now)
    if condition.op == "time_between":
        start = parse_hhmm(condition.value[0])
        end = parse_hhmm(condition.value[1])
        if start is None or end is None:
            return False
        current = _current_minutes(state, now)
        return start <= current < end if start < end else (current >= start or current < end)

    assert condition.key is not None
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
        case "in":
            return exists and isinstance(condition.value, list) and value in condition.value
        case "within" | "older_than":
            at = _as_time(value)
            if at is None:
                return False
            age = (now or datetime.now(UTC)) - at
            limit = parse_duration(condition.value)
            return age <= limit if condition.op == "within" else age > limit
    if not exists:
        return False
    try:
        match condition.op:
            case "gt":
                return value > condition.value
            case "gte":
                return value >= condition.value
            case "lt":
                return value < condition.value
            case "lte":
                return value <= condition.value
    except TypeError:
        return False
    return False
