"""Undo an agent turn: walk its journal backwards, deleting what it created and
restoring what it changed or deleted. Restores keep the original ids."""

import logging
from typing import Any

from app.db import (
    agent_changes,
    automations,
    namespaces,
    placements,
    screens,
    state,
    tools,
    widgets,
)
from app.db.database import Database
from app.models import (
    Automation,
    AutomationCreate,
    Change,
    Namespace,
    NamespaceCreate,
    Placement,
    Screen,
    SkippedChange,
    Tool,
    ToolCreate,
    UndoResult,
    Widget,
    WidgetCreate,
)
from app.models.screen import ScreenFields
from app.runtime.executor import source_for
from app.runtime.scheduler import Runner

from .automations import check_no_cycle, start_if_inputs_exist
from .tools import check_tool_unused

log = logging.getLogger(__name__)

EDITED_SINCE = "it was changed after this turn"

# Fields a person or the agent edits. The rest (timestamps, run status) move on
# their own and don't count as an edit.
_EDITABLE = {
    "automation": set(AutomationCreate.model_fields),
    "widget": set(WidgetCreate.model_fields),
    "screen": set(ScreenFields.model_fields) | {"placements"},
    "tool": set(ToolCreate.model_fields),
    "namespace": set(NamespaceCreate.model_fields),
}


class _Skip(Exception):
    """Leave this change alone, for the reason given."""


def _comparable(entity: str, value: dict[str, Any] | None) -> Any:
    if value is None:
        return None
    if entity == "state":
        return value["value"]
    if entity == "placement":
        return value
    picked = {k: v for k, v in value.items() if k in _EDITABLE[entity]}
    if entity == "screen":
        # Restoring one placement can change draw order among equal `z`.
        picked["placements"] = sorted(picked["placements"], key=lambda p: p["id"])
    return picked


def _dump(model) -> dict[str, Any] | None:
    return None if model is None else model.model_dump(mode="json")


async def _current(db: Database, change: Change) -> dict[str, Any] | None:
    """The entity as it is now, shaped like a journal value."""
    match change.entity:
        case "automation":
            return _dump(await automations.get(db, change.entity_id))
        case "widget":
            return _dump(await widgets.get(db, change.entity_id))
        case "screen":
            return _dump(await screens.get(db, change.entity_id))
        case "state":
            return _dump(await state.get(db, change.entity_id))
        case "tool":
            return _dump(await tools.get(db, change.entity_id))
        case "namespace":
            return _dump(await namespaces.get(db, change.entity_id))
        case "placement":
            screen_id = (change.before or change.after)["screen_id"]
            screen = await screens.get(db, screen_id)
            for p in screen.placements if screen else []:
                if p.id == change.entity_id:
                    return {"screen_id": screen_id, "placement": _dump(p)}
            return None


# --- reversing one change ------------------------------------------------------


async def _remove(db: Database, runner: Runner, change: Change) -> None:
    """Reverse a create."""
    match change.entity:
        case "automation":
            async with runner.hold(change.entity_id):
                await automations.delete(db, change.entity_id)
                # Only the value this automation wrote: not one someone else set.
                key = change.after["output_key"]
                entry = await state.get(db, key)
                if entry is not None and entry.source == source_for(change.entity_id):
                    await state.delete(db, key)
        case "widget":
            await widgets.delete(db, change.entity_id)
        case "screen":
            await screens.delete(db, change.entity_id)
        case "placement":
            await placements.remove(db, change.after["screen_id"], change.entity_id)
        case "state":
            await state.delete(db, change.entity_id)
        case "tool":
            await check_tool_unused(db, change.after["name"])
            await tools.delete(db, change.entity_id)
        case "namespace":
            await namespaces.delete(db, change.entity_id)


async def _restore(db: Database, runner: Runner, change: Change) -> None:
    """Reverse a change or delete: put `before` back."""
    before = change.before
    match change.entity:
        case "automation":
            automation = Automation.model_validate(before)
            # Skipped changes can leave a different graph than the turn started with.
            await check_no_cycle(db, automation, replacing=automation.id)
            await automations.restore(db, automation)
            await start_if_inputs_exist(db, runner, automation)
        case "widget":
            await widgets.restore(db, Widget.model_validate(before))
        case "screen":
            screen = Screen.model_validate(before)
            if change.after is not None:
                # An edit: only the screen's own fields. Its placements have their own entries.
                current = await screens.get(db, screen.id)
                screen = screen.model_copy(update={"placements": current.placements})
            await screens.restore(db, screen)
        case "placement":
            placement = Placement.model_validate(before["placement"])
            if await placements.restore(db, before["screen_id"], placement) is None:
                raise _Skip("its screen no longer exists")
        case "tool":
            if before["kind"] == "http":
                raise _Skip("tools of that kind no longer exist")
            await tools.restore(db, Tool.model_validate(before))
        case "namespace":
            await namespaces.restore(db, Namespace.model_validate(before))
        case "state":
            if await state.write(db, change.entity_id, before["value"], source=before["source"]):
                await runner.notify_changed([change.entity_id])


# --- undo ----------------------------------------------------------------------


async def undo_turn(db: Database, runner: Runner, turn_id: str) -> UndoResult:
    """Undo every change of the turn not undone yet, latest first. A change is
    skipped, and reported, if its entity was edited since or can't be put back."""
    undone: list[Change] = []
    skipped: list[SkippedChange] = []
    for change in reversed(await agent_changes.list_for_turn(db, turn_id, include_undone=False)):
        try:
            current = await _current(db, change)
            if _comparable(change.entity, current) != _comparable(change.entity, change.after):
                raise _Skip(EDITED_SINCE)
            if change.before is None:
                await _remove(db, runner, change)
            else:
                await _restore(db, runner, change)
        except Exception as exc:
            if not isinstance(exc, _Skip):
                log.warning("couldn't undo change %s: %s", change.id, exc)
            skipped.append(SkippedChange(change=change, reason=str(exc)))
            continue
        await agent_changes.mark_undone(db, change.id)
        undone.append(change)
    return UndoResult(undone=undone, skipped=skipped)
