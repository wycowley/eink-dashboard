"""Trigger graph: A → B when B's on_change schedule watches A's output key.
Disabled automations are included in the cycle check."""

from app.models import Automation, AutomationCreate
from app.models.automation import OnChangeSchedule


def watches(automation: AutomationCreate, key: str) -> bool:
    schedule = automation.schedule
    return isinstance(schedule, OnChangeSchedule) and key in schedule.keys


def find_cycle(
    candidate: AutomationCreate,
    existing: list[Automation],
    *,
    replacing: str | None = None,
) -> list[str] | None:
    """The trigger loop saving `candidate` would create, as names, or None."""
    nodes: dict[str, AutomationCreate] = {a.id: a for a in existing if a.id != replacing}
    candidate_id = replacing or "<new>"
    nodes[candidate_id] = candidate

    def next_ids(node_id: str) -> list[str]:
        key = nodes[node_id].output_key
        return [other for other, a in nodes.items() if watches(a, key)]

    path: list[str] = [candidate_id]
    on_path = {candidate_id}
    seen: set[str] = set()

    def dfs(node_id: str) -> list[str] | None:
        for nxt in next_ids(node_id):
            if nxt == candidate_id:
                return [nodes[i].name for i in [*path, candidate_id]]
            if nxt in on_path or nxt in seen:
                continue
            seen.add(nxt)
            path.append(nxt)
            on_path.add(nxt)
            if found := dfs(nxt):
                return found
            path.pop()
            on_path.discard(nxt)
        return None

    return dfs(candidate_id)
