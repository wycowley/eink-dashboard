"""The active screen, picking one by hand (web app or knob), and refreshing the panel."""

from fastapi import APIRouter

from app.display.loop import Display
from app.display.selection import Choice
from app.models.display import DisplayScreen, DisplayStatus, PinRequest

from .deps import Panel, ScreenSelector
from .errors import found

router = APIRouter(prefix="/display", tags=["display"])


def _status(choice: Choice, panel: Display | None) -> DisplayStatus:
    return DisplayStatus(
        screen_id=choice.screen.id if choice.screen else None,
        reason=choice.reason,
        pinned_until=choice.pinned_until,
        screens=[DisplayScreen(id=s.id, name=s.name) for s in choice.screens],
        panel=panel.status() if panel else None,
    )


def _poke(panel: Display | None, full: bool = False) -> None:
    if panel:
        panel.poke(full)


@router.get("")
async def get_display(selector: ScreenSelector, panel: Panel) -> DisplayStatus:
    return _status(await selector.active(), panel)


@router.put("/pin")
async def pin(selector: ScreenSelector, panel: Panel, data: PinRequest) -> DisplayStatus:
    """Show this screen for 15 minutes."""
    choice = found(await selector.pin(data.screen_id), "screen", data.screen_id)
    _poke(panel)
    return _status(choice, panel)


@router.delete("/pin")
async def unpin(selector: ScreenSelector, panel: Panel) -> DisplayStatus:
    choice = await selector.unpin()
    _poke(panel)
    return _status(choice, panel)


@router.post("/next")
async def next_screen(selector: ScreenSelector, panel: Panel) -> DisplayStatus:
    choice = await selector.step(1)
    _poke(panel)
    return _status(choice, panel)


@router.post("/previous")
async def previous_screen(selector: ScreenSelector, panel: Panel) -> DisplayStatus:
    choice = await selector.step(-1)
    _poke(panel)
    return _status(choice, panel)


@router.post("/refresh")
async def refresh(selector: ScreenSelector, panel: Panel, full: bool = False) -> DisplayStatus:
    """Update the panel now. `full=true` also clears ghosting."""
    _poke(panel, full)
    return _status(await selector.active(), panel)
