from datetime import datetime

from app.models import Automation, AutomationCreate
from app.models.automation import AutomationStatus, RunStatus

from .database import Database, from_json, new_id, now, to_json


def _row_to_automation(row) -> Automation:
    return Automation(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        schedule=from_json(row["schedule"]),
        tool=row["tool"],
        inputs=from_json(row["inputs"]),
        output_key=row["output_key"],
        enabled=bool(row["enabled"]),
        status=row["status"],
        last_run_at=row["last_run_at"],
        last_run_status=row["last_run_status"],
        last_error=row["last_error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _values(data: AutomationCreate) -> tuple:
    return (
        data.name,
        data.description,
        to_json(data.schedule.model_dump()),
        data.tool,
        to_json(data.inputs),
        data.output_key,
        int(data.enabled),
    )


async def create(
    db: Database, data: AutomationCreate, *, automation_id: str | None = None
) -> Automation:
    automation_id, ts = automation_id or new_id(), now()
    await db.execute(
        "INSERT INTO automations (id, name, description, schedule, tool, inputs, output_key, "
        "enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (automation_id, *_values(data), ts, ts),
    )
    return await get(db, automation_id)


async def restore(db: Database, automation: Automation) -> Automation:
    """Put an automation back as it was, keeping its id (undo). An existing row keeps
    its run status: the runs it records really happened."""
    await db.execute(
        "INSERT INTO automations (id, name, description, schedule, tool, inputs, output_key, "
        "enabled, status, last_run_at, last_run_status, last_error, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
        "description = excluded.description, schedule = excluded.schedule, "
        "tool = excluded.tool, inputs = excluded.inputs, output_key = excluded.output_key, "
        "enabled = excluded.enabled, updated_at = excluded.updated_at",
        (
            automation.id,
            *_values(automation),
            automation.status,
            automation.last_run_at.isoformat() if automation.last_run_at else None,
            automation.last_run_status,
            automation.last_error,
            automation.created_at.isoformat(),
            automation.updated_at.isoformat(),
        ),
    )
    return await get(db, automation.id)


async def get(db: Database, automation_id: str) -> Automation | None:
    row = await db.fetchone("SELECT * FROM automations WHERE id = ?", (automation_id,))
    return _row_to_automation(row) if row else None


async def list_all(db: Database, *, enabled_only: bool = False) -> list[Automation]:
    sql = "SELECT * FROM automations"
    if enabled_only:
        sql += " WHERE enabled = 1"
    rows = await db.fetchall(sql + " ORDER BY name")
    return [_row_to_automation(r) for r in rows]


async def update(db: Database, automation_id: str, data: AutomationCreate) -> Automation | None:
    count = await db.execute(
        "UPDATE automations SET name = ?, description = ?, schedule = ?, tool = ?, "
        "inputs = ?, output_key = ?, enabled = ?, updated_at = ? WHERE id = ?",
        (*_values(data), now(), automation_id),
    )
    return await get(db, automation_id) if count else None


async def record_run(
    db: Database,
    automation_id: str,
    status: RunStatus,
    *,
    error: str | None = None,
    at: datetime | None = None,
) -> None:
    await db.execute(
        "UPDATE automations SET last_run_at = ?, last_run_status = ?, last_error = ? "
        "WHERE id = ?",
        ((at.isoformat() if at else now()), status, error, automation_id),
    )


async def set_status(db: Database, automation_id: str, status: AutomationStatus) -> None:
    await db.execute(
        "UPDATE automations SET status = ?, updated_at = ? WHERE id = ?",
        (status, now(), automation_id),
    )


async def delete(db: Database, automation_id: str) -> bool:
    return await db.execute("DELETE FROM automations WHERE id = ?", (automation_id,)) > 0
