"""The rendered screen as an HTML page. Mounted at `/render`, not under `/api`."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.display.render import render_screen
from app.services import screens as service

from .deps import DB

router = APIRouter(prefix="/render", tags=["render"])

# No scripts; the only network access is https images.
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; img-src https: data:; font-src data:"
    ),
    "Cache-Control": "no-store",
}


@router.get("/{screen_id}", response_class=HTMLResponse)
async def render(db: DB, screen_id: str) -> HTMLResponse:
    screen = await service.get(db, screen_id)
    return HTMLResponse(await render_screen(db, screen), headers=_HEADERS)
