"""Skills: a guide plus the tools it unlocks. The model loads one with `load_skill`.

A thread's loaded skills aren't stored separately: they are the `load_skill`
calls in its history.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import Field

from app.models.common import Model

from ..tools.automations import AUTOMATION_TOOLS
from ..tools.base import AgentTool, ToolContext
from ..tools.integrations import INTEGRATION_TOOLS
from ..tools.layout import LAYOUT_TOOLS


@dataclass(frozen=True)
class Skill:
    name: str
    # One line for the base prompt: when to load it.
    summary: str
    tools: list[AgentTool]
    # Provider-hosted tools (e.g. web search), as Responses API definitions.
    hosted_tools: tuple[dict[str, Any], ...] = ()

    @property
    def guide(self) -> str:
        return Path(__file__).with_name(f"{self.name}.md").read_text()


SKILLS = {
    skill.name: skill
    for skill in [
        Skill(
            name="automations",
            summary="see, create, change, pause, delete or run automations; also for questions about them",
            tools=AUTOMATION_TOOLS,
        ),
        Skill(
            name="integrations",
            summary=(
                "connect a new service or API (API key, signing in to Google, or an MCP "
                "server), see or fix the user's connections and tools, "
                "replace a key, write code for a new tool, or call a connected service's "
                "API with run_code to answer a question"
            ),
            tools=INTEGRATION_TOOLS,
            hosted_tools=({"type": "web_search"},),
        ),
        Skill(
            name="layout",
            summary="see or change what the display shows: screens, the widgets on them, and where they sit",
            tools=LAYOUT_TOOLS,
        ),
    ]
}


class LoadSkillInput(Model):
    name: str = Field(description="One of: " + ", ".join(SKILLS))


async def _load_skill(ctx: ToolContext, data: LoadSkillInput) -> str:
    if data.name not in SKILLS:
        raise ValueError(f"no skill named {data.name!r}; choose from {list(SKILLS)}")
    if data.name in ctx.loaded_skills:
        return f"The {data.name} skill is already loaded; its guide is earlier in this conversation."
    return SKILLS[data.name].guide


LOAD_SKILL = AgentTool(
    name="load_skill",
    description=(
        "Load a skill before doing that kind of work. Returns its guide and gives you "
        "its tools from your next step on. A loaded skill stays loaded for the whole thread."
    ),
    input_model=LoadSkillInput,
    handler=_load_skill,
)


def loaded_skills(history: list[dict[str, Any]]) -> list[Skill]:
    """The skills this thread has loaded, in the order it loaded them."""
    loaded: dict[str, Skill] = {}
    for item in history:
        if item.get("type") != "function_call" or item.get("name") != LOAD_SKILL.name:
            continue
        if item.get("namespace"):
            continue
        try:
            name = json.loads(item.get("arguments") or "{}").get("name")
        except (json.JSONDecodeError, AttributeError):
            continue
        if name in SKILLS:
            loaded[name] = SKILLS[name]
    return list(loaded.values())
