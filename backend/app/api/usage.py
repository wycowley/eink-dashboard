"""LLM token usage and cost, from the agent and from automations."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.db import llm_calls
from app.models import UsageSummary

from .deps import DB

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("")
async def get_usage(db: DB, days: Annotated[int, Query(ge=1, le=365)] = 30) -> UsageSummary:
    """Totals for the last `days` days, by day and source, and by automation."""
    return UsageSummary(
        days=days,
        totals=await llm_calls.totals(db, days=days),
        by_day=await llm_calls.by_day(db, days=days),
        by_automation=await llm_calls.by_automation(db, days=days),
    )
