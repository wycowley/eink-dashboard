"""Tools the agent can call. Thin wrappers; shared logic belongs in `services/`."""

from .base import AgentTool, ToolContext
from .read import READ_TOOLS

# Always available, in every thread.
BASE_TOOLS: list[AgentTool] = [*READ_TOOLS]

__all__ = ["BASE_TOOLS", "AgentTool", "ToolContext"]
