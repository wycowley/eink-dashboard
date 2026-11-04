from fastapi import APIRouter

from .deps import DB

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(db: DB) -> dict:
    return {"ok": True, "schema_version": await db.schema_version()}
