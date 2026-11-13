"""Evaluating a `StateCondition` against current state values."""

from typing import Any

from app.models import StateCondition


def holds(condition: StateCondition | None, state: dict[str, Any]) -> bool:
    """No condition always holds. A missing key only satisfies `ne`."""
    if condition is None:
        return True
    exists = condition.key in state
    value = state.get(condition.key)
    match condition.op:
        case "exists":
            return exists
        case "truthy":
            return bool(value)
        case "eq":
            return exists and value == condition.value
        case "ne":
            return not exists or value != condition.value
    try:
        return value > condition.value if condition.op == "gt" else value < condition.value
    except TypeError:
        return False
