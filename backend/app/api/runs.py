"""The run log: recent automation runs, newest first."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.db import runs
from app.models import AutomationRun

from .deps import DB

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("")
async def list_runs(
    db: DB,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: datetime | None = None,
    automation_id: str | None = None,
    errors_only: bool = False,
) -> list[AutomationRun]:
    """Page back with `before` = the last entry's `started_at`."""
    return await runs.list_recent(
        db, limit=limit, before=before, automation_id=automation_id, errors_only=errors_only
    )
