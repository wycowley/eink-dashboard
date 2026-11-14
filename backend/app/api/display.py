"""The active screen, and picking one by hand (web app or knob)."""

from fastapi import APIRouter

from app.display.selection import Choice
from app.models.display import DisplayScreen, DisplayStatus, PinRequest

from .deps import ScreenSelector
from .errors import found

router = APIRouter(prefix="/display", tags=["display"])


def _status(choice: Choice) -> DisplayStatus:
    return DisplayStatus(
        screen_id=choice.screen.id if choice.screen else None,
        reason=choice.reason,
        pinned_until=choice.pinned_until,
        screens=[DisplayScreen(id=s.id, name=s.name) for s in choice.screens],
    )


@router.get("")
async def get_display(selector: ScreenSelector) -> DisplayStatus:
    return _status(await selector.active())


@router.put("/pin")
async def pin(selector: ScreenSelector, data: PinRequest) -> DisplayStatus:
    """Show this screen for 15 minutes."""
    return _status(found(await selector.pin(data.screen_id), "screen", data.screen_id))


@router.delete("/pin")
async def unpin(selector: ScreenSelector) -> DisplayStatus:
    return _status(await selector.unpin())


@router.post("/next")
async def next_screen(selector: ScreenSelector) -> DisplayStatus:
    return _status(await selector.step(1))


@router.post("/previous")
async def previous_screen(selector: ScreenSelector) -> DisplayStatus:
    return _status(await selector.step(-1))
