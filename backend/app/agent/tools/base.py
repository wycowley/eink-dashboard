"""What an agent tool is, and how one is called with the model's arguments."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.auth.callbacks import OAuthCallbacks
from app.db.database import Database
from app.models import RequestResult, UserRequest
from app.models.common import Model
from app.runtime.scheduler import Runner
from app.services.journal import Journal
from app.tools.images import hide_images

from ..drafts import Drafts

log = logging.getLogger(__name__)

MAX_OUTPUT_CHARS = 50_000


def format_output(result: Any) -> str:
    """A tool result as the text the model sees."""
    output = result if isinstance(result, str) else json.dumps(hide_images(result), default=str)
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + "\n[truncated]"
    return output


@dataclass(frozen=True)
class ToolContext:
    db: Database
    runner: Runner
    # The turn's journal: pass it to every mutating service call so the turn can be undone.
    journal: Journal | None = None
    # Shows the user a card in the chat and waits for the answer. None outside a chat turn.
    ask_user: Callable[[UserRequest], Awaitable[RequestResult]] | None = None
    # For sign-ins: where the relay is, the web app's address (where the relay sends the
    # browser back), and the sign-ins waiting for it.
    relay_url: str | None = None
    origin: str | None = None
    oauth_callbacks: OAuthCallbacks | None = None
    # Skills the thread has loaded so far; set by the loop each step.
    loaded_skills: frozenset[str] = frozenset()
    # Code tested in this turn. One per turn: what the user allowed ends with it.
    drafts: Drafts = field(default_factory=Drafts)


async def ask(ctx: ToolContext, request: UserRequest) -> RequestResult:
    if ctx.ask_user is None:
        raise RuntimeError("can't ask the user here")
    return await ctx.ask_user(request)


@dataclass(frozen=True)
class AgentTool:
    name: str
    # Written for the model.
    description: str
    input_model: type[Model]
    # Returns any JSON-serializable value.
    handler: Callable[[ToolContext, Any], Awaitable[Any]]

    def definition(self) -> dict[str, Any]:
        """What the model is told about this tool, as a Responses API function tool."""
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.input_model.model_json_schema(),
            "strict": False,
        }

    async def call(self, ctx: ToolContext, arguments: str) -> tuple[bool, str]:
        """Returns (ok, output). Never raises: errors go back to the model as text."""
        try:
            data = self.input_model.model_validate_json(arguments or "{}")
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_context=False, include_input=False)
            return False, f"invalid arguments: {json.dumps(errors)}"
        try:
            result = await self.handler(ctx, data)
        except Exception as exc:
            log.exception("agent tool %s failed", self.name)
            return False, f"{type(exc).__name__}: {exc}"
        return True, format_output(result)
