"""One row per LLM provider call: who made it, tokens, duration and cost."""

from datetime import UTC, datetime, timedelta

from app.models import AutomationUsage, DayUsage, UsageTotals

from .database import Database, now

_TOTALS = (
    "COUNT(*) AS calls, "
    "COALESCE(SUM(input_tokens), 0) AS input_tokens, "
    "COALESCE(SUM(cached_input_tokens), 0) AS cached_input_tokens, "
    "COALESCE(SUM(output_tokens), 0) AS output_tokens, "
    "COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens, "
    "SUM(cost_usd) AS cost_usd, "
    "COALESCE(SUM(cost_usd IS NULL), 0) AS unpriced_calls"
)
_FIELDS = tuple(UsageTotals.model_fields)


def _totals(row) -> dict:
    return {name: row[name] for name in _FIELDS}


async def record(
    db: Database,
    *,
    source: str,
    model: str,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    duration_ms: int,
    cost_usd: float | None,
    thread_id: str | None = None,
    turn_id: str | None = None,
    automation_id: str | None = None,
    run_id: str | None = None,
    error: str | None = None,
) -> None:
    await db.execute(
        "INSERT INTO llm_calls (at, source, thread_id, turn_id, automation_id, run_id, model, "
        "input_tokens, cached_input_tokens, output_tokens, reasoning_tokens, duration_ms, "
        "cost_usd, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            now(),
            source,
            thread_id,
            turn_id,
            automation_id,
            run_id,
            model,
            input_tokens,
            cached_input_tokens,
            output_tokens,
            reasoning_tokens,
            duration_ms,
            cost_usd,
            error,
        ),
    )


def _since(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


async def totals(db: Database, *, days: int | None = None) -> UsageTotals:
    where, params = ("WHERE at >= ?", (_since(days),)) if days else ("", ())
    row = await db.fetchone(f"SELECT {_TOTALS} FROM llm_calls {where}", params)
    return UsageTotals(**_totals(row))


async def thread_totals(db: Database, thread_id: str) -> UsageTotals:
    row = await db.fetchone(
        f"SELECT {_TOTALS} FROM llm_calls WHERE thread_id = ?", (thread_id,)
    )
    return UsageTotals(**_totals(row))


async def turn_totals(db: Database, thread_id: str) -> dict[str, UsageTotals]:
    """Keyed by turn id; turns with no calls are absent."""
    rows = await db.fetchall(
        f"SELECT turn_id, {_TOTALS} FROM llm_calls WHERE thread_id = ? GROUP BY turn_id",
        (thread_id,),
    )
    return {r["turn_id"]: UsageTotals(**_totals(r)) for r in rows}


async def context_tokens(db: Database, thread_id: str) -> int:
    """Context size after the thread's latest successful model call."""
    row = await db.fetchone(
        "SELECT input_tokens + output_tokens AS tokens FROM llm_calls "
        "WHERE thread_id = ? AND error IS NULL ORDER BY id DESC LIMIT 1",
        (thread_id,),
    )
    return row["tokens"] if row else 0


async def by_day(db: Database, *, days: int) -> list[DayUsage]:
    rows = await db.fetchall(
        f"SELECT substr(at, 1, 10) AS day, source, {_TOTALS} FROM llm_calls WHERE at >= ? "
        "GROUP BY day, source ORDER BY day DESC, source",
        (_since(days),),
    )
    return [DayUsage(day=r["day"], source=r["source"], **_totals(r)) for r in rows]


async def by_automation(db: Database, *, days: int) -> list[AutomationUsage]:
    rows = await db.fetchall(
        f"SELECT c.automation_id, a.name AS automation_name, {_TOTALS} FROM llm_calls c "
        "LEFT JOIN automations a ON a.id = c.automation_id "
        "WHERE c.at >= ? AND c.automation_id IS NOT NULL "
        "GROUP BY c.automation_id ORDER BY SUM(c.input_tokens + c.output_tokens) DESC",
        (_since(days),),
    )
    return [
        AutomationUsage(
            automation_id=r["automation_id"], automation_name=r["automation_name"], **_totals(r)
        )
        for r in rows
    ]
