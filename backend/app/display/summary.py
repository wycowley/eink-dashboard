"""A screen described in text: where each widget is, what it shows, what's wrong."""

from app.config import PANEL_HEIGHT, PANEL_WIDTH
from app.db import widgets as widget_repo
from app.db.database import Database
from app.models import Placement, Screen, StateCondition

from .render import RenderedScreen, render_screen
from .screenshot import BrowserUnavailable, Measured, measure

MAX_TEXT_CHARS = 200


def _condition(condition: StateCondition) -> str:
    if condition.op in ("exists", "truthy"):
        return f"{condition.key} {'exists' if condition.op == 'exists' else 'is truthy'}"
    return f"{condition.key} {condition.op} {condition.value!r}"


def _eligibility(screen: Screen) -> str:
    parts = []
    if screen.rules.days_of_week is not None:
        parts.append(f"on days {screen.rules.days_of_week} (0 = Monday)")
    if screen.rules.when is not None:
        parts.append(f"when {_condition(screen.rules.when)}")
    return "eligible " + (" and ".join(parts) if parts else "always")


def _overlap(a: Placement, b: Placement) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def _placement_lines(
    placement: Placement,
    name: str,
    page: RenderedScreen,
    measured: dict[str, Measured] | None,
    visible: list[Placement],
) -> list[str]:
    p = placement
    head = (
        f'- placement {p.id}: widget "{name}" ({p.widget_id}) '
        f"at x={p.x} y={p.y}, {p.w}x{p.h}, z={p.z}"
    )
    if p.when is not None:
        head += f", only when {_condition(p.when)}"
    lines = [head]

    rendered = page.widgets.get(p.id)
    if rendered is None:
        lines.append("  hidden right now: its condition is false")
        return lines

    if rendered.error:
        lines.append(f"  PROBLEM: template error: {rendered.error}")
    size = measured.get(p.id) if measured else None
    if size is not None and not rendered.error:
        text = size.text
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS] + "…"
        lines.append(f'  shows: "{text}"' if text else "  shows no text")
        if size.width > p.w or size.height > p.h:
            lines.append(
                f"  PROBLEM: content is {size.width}x{size.height}, "
                f"larger than its {p.w}x{p.h} box, so it is cut off"
            )
    if rendered.reads:
        lines.append(f"  reads state: {', '.join(rendered.reads)}")
    missing = [key for key in rendered.reads if key not in page.state]
    if missing:
        lines.append(f"  PROBLEM: these state keys don't exist: {', '.join(missing)}")
    overlapping = [o.id for o in visible if o.id != p.id and _overlap(p, o)]
    if overlapping:
        lines.append(f"  PROBLEM: overlaps placement {', '.join(overlapping)}")
    return lines


async def describe_screen(db: Database, screen: Screen) -> str:
    page = await render_screen(db, screen)
    try:
        measured = await measure(page.html)
    except BrowserUnavailable:
        measured = None
    widgets = await widget_repo.get_many(db, [p.widget_id for p in screen.placements])
    visible = [p for p in screen.placements if p.id in page.widgets]

    lines = [
        f'Screen "{screen.name}" ({screen.id}), {PANEL_WIDTH}x{PANEL_HEIGHT}, '
        f"{'enabled' if screen.enabled else 'disabled'}, priority {screen.priority}, "
        f"{_eligibility(screen)}"
    ]
    if not screen.placements:
        lines.append("No widgets placed yet.")
    else:
        lines.append("Placements, back to front:")
    for placement in screen.placements:
        name = widgets[placement.widget_id].name if placement.widget_id in widgets else "?"
        lines += _placement_lines(placement, name, page, measured, visible)

    if measured is None:
        lines.append("Couldn't measure the rendered page, so text and overflow are unchecked.")
    problems = sum("PROBLEM:" in line for line in lines)
    if screen.placements:
        lines.append(f"{problems} problem(s) to fix." if problems else "No problems found.")
    return "\n".join(lines)
