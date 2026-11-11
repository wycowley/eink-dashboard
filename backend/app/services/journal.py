"""The per-turn change journal. Mutating services take an optional `Journal`: the
agent passes its turn's, the API passes none. Undo is planned (build step 5)."""

from typing import Any

from app.db import agent_changes
from app.db.database import Database
from app.models import Change, ChangeEntity
from app.models.common import Model

# What a journal entry stores for an entity: a model, or plain JSON.
Value = Model | dict[str, Any] | None


def _json(value: Value) -> dict[str, Any] | None:
    return value.model_dump(mode="json") if isinstance(value, Model) else value


class Journal:
    """Records one turn's changes. Never pass it secret values."""

    def __init__(self, db: Database, turn_id: str):
        self.db = db
        self.turn_id = turn_id

    async def record(
        self, entity: ChangeEntity, entity_id: str, before: Value, after: Value
    ) -> Change:
        """`before=None` for a create, `after=None` for a delete."""
        return await agent_changes.add(
            self.db, self.turn_id, entity, entity_id, _json(before), _json(after)
        )

    async def changes(self) -> list[Change]:
        """This turn's changes that haven't been undone, in order."""
        return await agent_changes.list_for_turn(self.db, self.turn_id, include_undone=False)


async def record(
    journal: Journal | None, entity: ChangeEntity, entity_id: str, before: Value, after: Value
) -> None:
    """Record if there is a journal (an agent turn); do nothing for the API."""
    if journal is not None:
        await journal.record(entity, entity_id, before, after)
