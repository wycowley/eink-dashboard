"""Where the data an automation sends out comes from."""

import json
from typing import Any

from app.db import automations, state
from app.db.database import Database
from app.models import Automation, AutomationCreate, AutomationSnapshot, Tool, ToolSnapshot
from app.models.automation import state_ref

from .clock import SOURCE as CLOCK_SOURCE

# State written by the user or the clock needs no approval to send.
TRUSTED_SOURCES = {"user", CLOCK_SOURCE}


def state_keys(inputs: Any) -> set[str]:
    """Every key `inputs` reads with `$state`."""
    if (key := state_ref(inputs)) is not None:
        return {key}
    if isinstance(inputs, dict):
        inputs = list(inputs.values())
    if isinstance(inputs, list):
        return set().union(*(state_keys(v) for v in inputs))
    return set()


async def origins(
    db: Database, automation_id: str, tool_name: str, inputs: dict[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    """By key: the automations that write it now, and whatever wrote the stored value."""
    waiting = state_keys(inputs)
    if not waiting:
        return {}
    existing = await automations.list_all(db)
    itself = json.dumps({"tool": tool_name, "inputs": inputs}, sort_keys=True)
    found: dict[str, dict[str, dict[str, Any]]] = {}
    seen: set[str] = set()

    def add(key: str, writers: list[dict[str, Any]]) -> None:
        unique = {json.dumps(w, sort_keys=True): w for w in writers}
        unique.pop(itself, None)
        found.setdefault(key, {}).update(unique)

    while waiting:
        key = waiting.pop()
        seen.add(key)
        writers = [a for a in existing if a.output_key == key and a.id != automation_id]
        add(key, [{"tool": a.tool, "inputs": a.inputs} for a in writers])
        waiting |= set().union(*(state_keys(a.inputs) for a in writers)) - seen
        entry = await state.get(db, key)
        if entry is None or entry.source in TRUSTED_SOURCES:
            continue
        made_from = await state.get_origins(db, key)
        if made_from is None:
            made_from = {key: [{"source": entry.source}]}
        for made_key, makers in made_from.items():
            add(made_key, makers)
    return {key: [unique[k] for k in sorted(unique)] for key, unique in found.items()}


async def made_from(db: Database, automation: Automation) -> dict[str, list[dict[str, Any]]]:
    """What the value this run writes comes from."""
    read = await origins(db, automation.id, automation.tool, automation.inputs)
    own = {"tool": automation.tool, "inputs": automation.inputs}
    return read | {automation.output_key: [*read.get(automation.output_key, []), own]}


async def snapshot(
    db: Database, automation_id: str, data: AutomationCreate, tool: Tool
) -> AutomationSnapshot:
    return AutomationSnapshot(
        tool_id=tool.id,
        tool_fingerprint=ToolSnapshot.of(tool).fingerprint(),
        inputs=data.inputs,
        schedule=data.schedule.model_dump(mode="json"),
        origins=await origins(db, automation_id, data.tool, data.inputs),
    )
