"""The run log: one row per automation run, with the LLM tokens and cost it used."""

from datetime import UTC, datetime, timedelta

from app.models import AutomationRun

from .database import Database


async def record(
    db: Database,
    *,
    run_id: str,
    automation_id: str,
    automation_name: str,
    triggered_by: str,
    started_at: str,
    duration_ms: int,
    status: str,
    changed: bool,
    error: str | None,
) -> None:
    await db.execute(
        "INSERT INTO automation_runs (id, automation_id, automation_name, triggered_by, "
        "started_at, duration_ms, status, changed, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            automation_id,
            automation_name,
            triggered_by,
            started_at,
            duration_ms,
            status,
            int(changed),
            error,
        ),
    )


async def list_recent(
    db: Database,
    *,
    limit: int = 50,
    before: datetime | None = None,
    automation_id: str | None = None,
    errors_only: bool = False,
) -> list[AutomationRun]:
    """Newest first. Page with `before` = the last entry's `started_at`."""
    where, params = [], []
    if before:
        where.append("r.started_at < ?")
        params.append(before.astimezone(UTC).isoformat())
    if automation_id:
        where.append("r.automation_id = ?")
        params.append(automation_id)
    if errors_only:
        where.append("r.status != 'ok'")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = await db.fetchall(
        "SELECT r.*, COALESCE(SUM(c.input_tokens + c.output_tokens), 0) AS tokens, "
        "SUM(c.cost_usd) AS cost_usd FROM automation_runs r "
        f"LEFT JOIN llm_calls c ON c.run_id = r.id {clause} "
        "GROUP BY r.id ORDER BY r.started_at DESC LIMIT ?",
        (*params, limit),
    )
    return [
        AutomationRun(
            id=r["id"],
            automation_id=r["automation_id"],
            automation_name=r["automation_name"],
            triggered_by=r["triggered_by"],
            started_at=r["started_at"],
            duration_ms=r["duration_ms"],
            status=r["status"],
            changed=bool(r["changed"]),
            error=r["error"],
            tokens=r["tokens"],
            cost_usd=r["cost_usd"],
        )
        for r in rows
    ]


async def prune(db: Database, *, keep_days: int) -> int:
    """Deletes runs older than `keep_days`; returns how many."""
    cutoff = (datetime.now(UTC) - timedelta(days=keep_days)).isoformat()
    return await db.execute("DELETE FROM automation_runs WHERE started_at < ?", (cutoff,))
