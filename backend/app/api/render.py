"""The rendered screen as an HTML page or a PNG. Mounted at `/render`, not under `/api`."""

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, Response

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.db import state as state_repo
from app.display.render import render_screen, render_widget_page
from app.display.screenshot import take_screenshot
from app.services import screens as service
from app.services import widgets as widget_service

from .deps import DB, AppSettings

router = APIRouter(prefix="/render", tags=["render"])

_HEADERS = {"Cache-Control": "no-store"}


@router.get("/widgets/{widget_id}", response_class=HTMLResponse)
async def render_widget(
    db: DB,
    widget_id: str,
    w: int | None = Query(default=None, gt=0, le=PANEL_WIDTH),
    h: int | None = Query(default=None, gt=0, le=PANEL_HEIGHT),
) -> HTMLResponse:
    """One widget with current state, at `w`x`h` (default: its default size)."""
    widget = await widget_service.get(db, widget_id)
    state = {entry.key: entry.value for entry in await state_repo.list_all(db)}
    html = render_widget_page(widget, state, w or widget.default_w, h or widget.default_h)
    return HTMLResponse(html, headers=_HEADERS)


@router.get("/{screen_id}.png")
async def render_image(db: DB, settings: AppSettings, screen_id: str) -> Response:
    """The screen as the panel shows it."""
    screen = await service.get(db, screen_id)
    page = await render_screen(db, screen)
    png = await take_screenshot(page.html, settings.panel_gray_levels)
    return Response(png, media_type="image/png", headers=_HEADERS)


@router.get("/{screen_id}", response_class=HTMLResponse)
async def render(db: DB, screen_id: str) -> HTMLResponse:
    screen = await service.get(db, screen_id)
    return HTMLResponse((await render_screen(db, screen)).html, headers=_HEADERS)
