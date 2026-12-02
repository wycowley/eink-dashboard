"""Tools of the `layout` skill: screens, widgets and placements.

Anything that changes what a screen shows returns that screen's summary.
"""

from typing import Any

from pydantic import Field

from app.db import screens, widgets
from app.display.summary import describe_screen
from app.models import PlacementCreate, PlacementUpdate, ScreenCreate, ScreenUpdate, WidgetCreate
from app.models.common import Model
from app.models.state import StateCondition
from app.models.widget import WidgetPatch
from app.services import screens as screen_service
from app.services import widgets as widget_service

from .base import AgentTool, ToolContext
from .read import IdInput, NoInput
from .undo import UNDO_CHANGES


class UpdateScreenInput(Model):
    id: str
    changes: ScreenUpdate = Field(description="Only the fields to change.")


class UpdateWidgetInput(Model):
    id: str
    changes: WidgetPatch = Field(description="Only the fields to change.")


class EditTemplateInput(Model):
    id: str
    old: str = Field(description="Text that appears exactly once in the template.")
    new: str = Field(description="What to put in its place.")


class PlaceWidgetInput(Model):
    screen_id: str
    widget_id: str
    x: int
    y: int
    w: int | None = Field(default=None, description="Defaults to the widget's default width.")
    h: int | None = Field(default=None, description="Defaults to the widget's default height.")
    when: StateCondition | None = Field(
        default=None, description="Show the widget only while this holds."
    )
    z: int = Field(default=0, description="Higher draws on top.")


class UpdatePlacementInput(Model):
    screen_id: str
    placement_id: str
    changes: PlacementUpdate = Field(
        description='Only the fields to change. `"when": null` removes the condition.'
    )


class PlacementInput(Model):
    screen_id: str
    placement_id: str


async def _view(ctx: ToolContext, screen_id: str) -> str:
    return await describe_screen(ctx.db, await screen_service.get(ctx.db, screen_id))


async def _view_screens_with(ctx: ToolContext, widget_id: str) -> str:
    """The first screen that places the widget in full, the others as their problems only."""
    using = [
        screen
        for screen in await screens.list_all(ctx.db)
        if any(p.widget_id == widget_id for p in screen.placements)
    ]
    if not using:
        return "Saved. This widget isn't on any screen yet."
    return "\n\n".join(
        [
            await describe_screen(ctx.db, screen, problems_only=i > 0)
            for i, screen in enumerate(using)
        ]
    )


async def _list_screens(ctx: ToolContext, data: NoInput) -> list[dict[str, Any]]:
    return [
        {
            **s.model_dump(mode="json", include={"id", "name", "description", "enabled", "priority", "rules"}),
            "widgets_placed": len(s.placements),
        }
        for s in await screens.list_all(ctx.db)
    ]


async def _view_screen(ctx: ToolContext, data: IdInput) -> str:
    return await _view(ctx, data.id)


async def _create_screen(ctx: ToolContext, data: ScreenCreate) -> str:
    screen = await screen_service.create(ctx.db, data, journal=ctx.journal)
    return await describe_screen(ctx.db, screen)


async def _update_screen(ctx: ToolContext, data: UpdateScreenInput) -> str:
    screen = await screen_service.update(ctx.db, data.id, data.changes, journal=ctx.journal)
    return await describe_screen(ctx.db, screen)


async def _delete_screen(ctx: ToolContext, data: IdInput) -> str:
    await screen_service.delete(ctx.db, data.id, journal=ctx.journal)
    return "deleted"


async def _list_widgets(ctx: ToolContext, data: NoInput) -> list[dict[str, Any]]:
    return [
        w.model_dump(mode="json", include={"id", "name", "description", "default_w", "default_h"})
        for w in await widgets.list_all(ctx.db)
    ]


async def _get_widget(ctx: ToolContext, data: IdInput) -> dict[str, Any]:
    return (await widget_service.get(ctx.db, data.id)).model_dump(mode="json")


async def _create_widget(ctx: ToolContext, data: WidgetCreate) -> dict[str, Any]:
    widget = await widget_service.create(ctx.db, data, journal=ctx.journal)
    return widget.model_dump(mode="json", include={"id", "name", "default_w", "default_h"})


async def _update_widget(ctx: ToolContext, data: UpdateWidgetInput) -> str:
    await widget_service.patch(ctx.db, data.id, data.changes, journal=ctx.journal)
    return await _view_screens_with(ctx, data.id)


async def _edit_template(ctx: ToolContext, data: EditTemplateInput) -> str:
    widget = await widget_service.get(ctx.db, data.id)
    found = widget.template.count(data.old)
    if found != 1:
        raise ValueError(f"`old` appears {found} times in the template; it must appear exactly once")
    changes = WidgetPatch(template=widget.template.replace(data.old, data.new))
    await widget_service.patch(ctx.db, data.id, changes, journal=ctx.journal)
    return await _view_screens_with(ctx, data.id)


async def _delete_widget(ctx: ToolContext, data: IdInput) -> str:
    await widget_service.delete(ctx.db, data.id, journal=ctx.journal)
    return "deleted"


async def _place_widget(ctx: ToolContext, data: PlaceWidgetInput) -> str:
    widget = await widget_service.get(ctx.db, data.widget_id)
    placement = PlacementCreate(
        widget_id=widget.id,
        x=data.x,
        y=data.y,
        w=data.w or widget.default_w,
        h=data.h or widget.default_h,
        when=data.when,
        z=data.z,
    )
    await screen_service.add_placement(ctx.db, data.screen_id, placement, journal=ctx.journal)
    return await _view(ctx, data.screen_id)


async def _update_placement(ctx: ToolContext, data: UpdatePlacementInput) -> str:
    await screen_service.update_placement(
        ctx.db, data.screen_id, data.placement_id, data.changes, journal=ctx.journal
    )
    return await _view(ctx, data.screen_id)


async def _remove_placement(ctx: ToolContext, data: PlacementInput) -> str:
    await screen_service.remove_placement(
        ctx.db, data.screen_id, data.placement_id, journal=ctx.journal
    )
    return await _view(ctx, data.screen_id)


_SUMMARY = "Returns the screen's summary: each widget's box, what it shows, and any problems."

LAYOUT_TOOLS = [
    AgentTool(
        name="list_screens",
        description="List the screens: id, name, priority, trigger, and how many widgets it places.",
        input_model=NoInput,
        handler=_list_screens,
    ),
    AgentTool(
        name="view_screen",
        description=(
            "See a screen as it renders right now: each placed widget's box, the text "
            "it shows, the state it reads, and problems (cut-off content, overlaps, "
            "template errors, missing state)."
        ),
        input_model=IdInput,
        handler=_view_screen,
    ),
    AgentTool(
        name="create_screen",
        description="Create a screen, optionally with placements. " + _SUMMARY,
        input_model=ScreenCreate,
        handler=_create_screen,
    ),
    AgentTool(
        name="update_screen",
        description=(
            "Change a screen's name, rules, priority or enabled flag. Doesn't touch "
            "its placements. " + _SUMMARY
        ),
        input_model=UpdateScreenInput,
        handler=_update_screen,
    ),
    AgentTool(
        name="delete_screen",
        description="Delete a screen and its placements. The widgets stay.",
        input_model=IdInput,
        handler=_delete_screen,
    ),
    AgentTool(
        name="list_widgets",
        description="List the widgets: id, name, description and default size.",
        input_model=NoInput,
        handler=_list_widgets,
    ),
    AgentTool(
        name="get_widget",
        description="One widget in full, including its template.",
        input_model=IdInput,
        handler=_get_widget,
    ),
    AgentTool(
        name="create_widget",
        description="Create a widget. It shows nowhere until you place it with place_widget.",
        input_model=WidgetCreate,
        handler=_create_widget,
    ),
    AgentTool(
        name="update_widget",
        description=(
            "Change some fields of a widget; use it to rewrite a whole template. "
            "Returns the summary of a screen that places it, and the problems on the others."
        ),
        input_model=UpdateWidgetInput,
        handler=_update_widget,
    ),
    AgentTool(
        name="edit_widget_template",
        description=(
            "Replace one piece of a widget's template, for small fixes. Returns the "
            "summary of a screen that places it, and the problems on the others."
        ),
        input_model=EditTemplateInput,
        handler=_edit_template,
    ),
    AgentTool(
        name="delete_widget",
        description="Delete a widget. Fails while a screen still places it.",
        input_model=IdInput,
        handler=_delete_widget,
    ),
    AgentTool(
        name="place_widget",
        description="Put a widget on a screen in a pixel box. " + _SUMMARY,
        input_model=PlaceWidgetInput,
        handler=_place_widget,
    ),
    AgentTool(
        name="update_placement",
        description="Move, resize or re-condition a placed widget. " + _SUMMARY,
        input_model=UpdatePlacementInput,
        handler=_update_placement,
    ),
    AgentTool(
        name="remove_placement",
        description="Take a widget off a screen. The widget itself stays. " + _SUMMARY,
        input_model=PlacementInput,
        handler=_remove_placement,
    ),
    UNDO_CHANGES,
]
