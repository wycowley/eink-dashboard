import json

import pytest

from app.agent.skills import SKILLS
from app.agent.tools import ToolContext
from app.db import screens, state, threads, widgets
from app.models import ThreadCreate
from app.runtime.scheduler import Runner
from app.services.journal import Journal

TOOLS = {tool.name: tool for tool in SKILLS["layout"].tools}

WEATHER = """{% set w = state["weather.now"] %}
<style>.t { font-size: 40px; }</style>
<div class="t">{% if w %}{{ w.temperature | round | int }} degrees{% else %}No weather yet{% endif %}</div>"""


@pytest.fixture
async def ctx(db):
    thread = await threads.create(db, ThreadCreate())
    turn = await threads.start_turn(db, thread.id)
    return ToolContext(db=db, runner=Runner(db), journal=Journal(db, turn.id))


async def use(ctx, tool, /, **arguments):
    ok, output = await TOOLS[tool].call(ctx, json.dumps(arguments))
    assert ok, output
    return output


def measured(summary):
    if "Couldn't measure" in summary:
        pytest.skip("Chromium isn't installed")
    return summary


async def _weather_on_a_screen(ctx):
    widget = json.loads(
        await use(ctx, "create_widget", name="Weather", template=WEATHER, default_w=300, default_h=100)
    )
    await use(ctx, "create_screen", name="Home")
    [screen] = await screens.list_all(ctx.db)
    summary = await use(ctx, "place_widget", screen_id=screen.id, widget_id=widget["id"], x=20, y=20)
    [placement] = (await screens.get(ctx.db, screen.id)).placements
    return widget["id"], screen.id, placement.id, summary


async def test_summary_shows_boxes_text_and_missing_state(ctx):
    widget_id, screen_id, placement_id, summary = await _weather_on_a_screen(ctx)

    assert 'Screen "Home"' in summary and "eligible always" in summary
    # Sized from the widget's defaults.
    assert f'placement {placement_id}: widget "Weather" ({widget_id}) at x=20 y=20, 300x100' in summary
    assert "reads state: weather.now" in summary
    assert "PROBLEM: these state keys don't exist: weather.now" in summary
    assert 'shows: "No weather yet"' in measured(summary)

    await state.write(ctx.db, "weather.now", {"temperature": 60.6})
    summary = await use(ctx, "view_screen", id=screen_id)
    assert 'shows: "61 degrees"' in summary and "No problems found." in summary


async def test_summary_reports_overflow_overlap_errors_and_hidden(ctx):
    _, screen_id, placement_id, _ = await _weather_on_a_screen(ctx)
    tall = json.loads(
        await use(ctx, "create_widget", name="Tall", template='<div style="height: 300px">x</div>')
    )
    broken = json.loads(await use(ctx, "create_widget", name="Broken", template="{{ 1 / 0 }}"))
    await use(ctx, "place_widget", screen_id=screen_id, widget_id=tall["id"], x=100, y=40, w=200, h=100)
    await use(ctx, "place_widget", screen_id=screen_id, widget_id=broken["id"], x=400, y=300, w=200, h=100)
    summary = await use(
        ctx, "place_widget", screen_id=screen_id, widget_id=tall["id"], x=600, y=20, w=100, h=100,
        when={"key": "weather.rain", "op": "truthy"},
    )

    assert f"PROBLEM: overlaps placement {placement_id}" in summary
    assert "PROBLEM: template error: ZeroDivisionError" in summary
    assert "only when weather.rain is truthy" in summary
    assert "hidden right now: its condition is false" in summary
    assert "PROBLEM: content is 200x300, larger than its 200x100 box" in measured(summary)


async def test_editing_widgets_and_placements(ctx):
    widget_id, screen_id, placement_id, _ = await _weather_on_a_screen(ctx)
    await state.write(ctx.db, "weather.now", {"temperature": 60.6})

    summary = await use(ctx, "edit_widget_template", id=widget_id, old="degrees", new="°F")
    assert "weather.now" in summary
    assert "°F" in (await widgets.get(ctx.db, widget_id)).template

    ok, output = await TOOLS["edit_widget_template"].call(
        ctx, json.dumps({"id": widget_id, "old": "nope", "new": "x"})
    )
    assert not ok and "appears 0 times" in output

    await use(ctx, "update_widget", id=widget_id, changes={"name": "Temperature"})
    widget = await widgets.get(ctx.db, widget_id)
    assert (widget.name, widget.default_w) == ("Temperature", 300) and "°F" in widget.template

    summary = await use(
        ctx, "update_placement", screen_id=screen_id, placement_id=placement_id,
        changes={"x": 400, "when": {"key": "weather.now", "op": "exists"}},
    )
    assert "at x=400 y=20, 300x100" in summary and "only when weather.now exists" in summary

    ok, output = await TOOLS["update_placement"].call(
        ctx, json.dumps({"screen_id": screen_id, "placement_id": placement_id, "changes": {"x": 700}})
    )
    assert not ok and "extends past" in output

    ok, output = await TOOLS["delete_widget"].call(ctx, json.dumps({"id": widget_id}))
    assert not ok and "used by screens" in output

    assert "No widgets placed yet." in await use(
        ctx, "remove_placement", screen_id=screen_id, placement_id=placement_id
    )
    assert await use(ctx, "delete_widget", id=widget_id) == "deleted"
    [listed] = json.loads(await use(ctx, "list_screens"))
    assert (listed["name"], listed["widgets_placed"]) == ("Home", 0)


async def test_undo_removes_what_the_turn_built(ctx):
    await _weather_on_a_screen(ctx)
    undone = json.loads(await use(ctx, "undo_changes"))

    assert len(undone["undone"]) == 3 and undone["skipped"] == []
    assert await screens.list_all(ctx.db) == [] and await widgets.list_all(ctx.db) == []
