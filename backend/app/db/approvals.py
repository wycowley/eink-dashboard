from app.models import Approval, AutomationSnapshot, ToolSnapshot
from app.models.approval import ApprovalKind

from .database import Database, from_json, now, to_json


def _row_to_approval(row) -> Approval:
    return Approval(
        subject_id=row["subject_id"],
        hash=row["hash"],
        kind=row["kind"],
        snapshot=from_json(row["snapshot"]),
        turn_id=row["turn_id"],
        approved_at=row["approved_at"],
    )


def _kind(snapshot: ToolSnapshot | AutomationSnapshot) -> ApprovalKind:
    return "tool" if isinstance(snapshot, ToolSnapshot) else "automation"


async def add(
    db: Database,
    subject_id: str,
    snapshot: ToolSnapshot | AutomationSnapshot,
    *,
    turn_id: str | None = None,
) -> None:
    await db.execute(
        "INSERT INTO approvals (subject_id, hash, kind, snapshot, turn_id, approved_at) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(subject_id, hash) DO UPDATE SET "
        "turn_id = excluded.turn_id, approved_at = excluded.approved_at",
        (
            subject_id,
            snapshot.fingerprint(),
            _kind(snapshot),
            to_json(snapshot.model_dump(mode="json")),
            turn_id,
            now(),
        ),
    )


async def is_approved(
    db: Database, subject_id: str, snapshot: ToolSnapshot | AutomationSnapshot
) -> bool:
    row = await db.fetchone(
        "SELECT 1 FROM approvals WHERE kind = ? AND subject_id = ? AND hash = ?",
        (_kind(snapshot), subject_id, snapshot.fingerprint()),
    )
    if row is not None or isinstance(snapshot, ToolSnapshot):
        return row is not None
    return any(
        AutomationSnapshot.model_validate(a.snapshot).covers(snapshot)
        for a in await list_for(db, subject_id)
        if a.kind == "automation"
    )


async def list_for(db: Database, subject_id: str) -> list[Approval]:
    """Oldest first."""
    rows = await db.fetchall(
        "SELECT * FROM approvals WHERE subject_id = ? ORDER BY approved_at, rowid", (subject_id,)
    )
    return [_row_to_approval(r) for r in rows]
