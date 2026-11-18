"""Agent changes: one journal entry per edit an agent turn made, for undo."""

from datetime import datetime
from typing import Any, Literal

from pydantic import computed_field

from .common import Model

ChangeEntity = Literal[
    "automation", "widget", "screen", "placement", "state", "tool", "namespace"
]
ChangeKind = Literal["created", "changed", "deleted"]


class Change(Model):
    id: int
    turn_id: str
    # Order within the turn; undo walks it backwards.
    seq: int
    entity: ChangeEntity
    # A state change's id is its key.
    entity_id: str
    # The entity as JSON. None before = created, None after = deleted.
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    undone_at: datetime | None = None

    @computed_field
    @property
    def kind(self) -> ChangeKind:
        if self.before is None:
            return "created"
        return "deleted" if self.after is None else "changed"


class SkippedChange(Model):
    change: Change
    # Why undo left it alone, for the user and the model.
    reason: str


class UndoResult(Model):
    # Latest first: the order they were undone in.
    undone: list[Change]
    skipped: list[SkippedChange]
