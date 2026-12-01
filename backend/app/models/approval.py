"""What a user has approved. An approval is for exact content, found by its fingerprint:
changing anything in it leaves the tool unapproved, with nothing to reset."""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from .common import Model
from .tool import CodeToolConfig, HttpMethod, SecretPlace, ToolCreate

ApprovalKind = Literal["tool", "automation"]


class ToolSnapshot(Model):
    """Everything about a code tool that decides what it does and reaches. Its name and
    description aren't here, so renaming it doesn't ask again."""

    source: str
    hosts: list[str]
    methods: list[HttpMethod]
    allow_local: bool
    secret_places: list[SecretPlace]
    secrets: list[str]
    connection_id: str | None
    # Its defaults are the inputs a run uses.
    input_schema: dict[str, Any]

    @classmethod
    def of(cls, tool: ToolCreate) -> "ToolSnapshot":
        config = CodeToolConfig.model_validate(tool.config)
        return cls(
            source=config.source,
            hosts=sorted(set(config.hosts)),
            methods=sorted(set(config.methods)),
            allow_local=config.allow_local,
            secret_places=sorted(set(config.secret_places)),
            secrets=sorted(set(tool.secrets)),
            connection_id=tool.connection_id,
            input_schema=tool.input_schema,
        )

    def fingerprint(self) -> str:
        return _fingerprint("tool", self.model_dump(mode="json"))


class AutomationSnapshot(Model):
    """Everything that decides what an automation with a networked code tool sends out."""

    tool_id: str
    tool_fingerprint: str
    inputs: dict[str, Any]
    schedule: dict[str, Any]
    # Where each state value it reads comes from, and what those read in turn. An
    # origin is an automation's tool and inputs, or another writer of state.
    origins: dict[str, list[dict[str, Any]]]

    def fingerprint(self) -> str:
        return _fingerprint("automation", self.model_dump(mode="json"))

    def covers(self, other: "AutomationSnapshot") -> bool:
        """Whether `other` is the same but for sending data from fewer places."""
        same = self.model_copy(update={"origins": other.origins})
        return same.fingerprint() == other.fingerprint() and all(
            origin in self.origins.get(key, [])
            for key, origins in other.origins.items()
            for origin in origins
        )


def call_fingerprint(tool_id: str, snapshot: ToolSnapshot, inputs: dict[str, Any]) -> str:
    """One direct call with exactly these inputs."""
    return _fingerprint("call", [tool_id, snapshot.fingerprint(), inputs])


def _fingerprint(kind: str, value: Any) -> str:
    text = json.dumps([kind, 1, value], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


class Approval(Model):
    subject_id: str
    hash: str
    kind: ApprovalKind
    snapshot: dict[str, Any]
    turn_id: str | None = None
    approved_at: datetime


# --- what the card shows ---------------------------------------------------------


class CodeLine(Model):
    kind: Literal["same", "added", "removed"] = "same"
    text: str


class TestedRequest(Model):
    method: str
    url: str
    status: int | None = None
    error: str | None = None


class ToolTest(Model):
    """A test of exactly the code being approved."""

    fingerprint: str
    ok: bool
    inputs: str
    # The result as JSON, or the error.
    output: str
    logs: str = ""
    requests: list[TestedRequest] = Field(default_factory=list)


class ToolReview(Model):
    """What approving a card records, and the code to show. The card and the approval
    come from the same object, so they can't differ."""

    kind: Literal["tool"] = "tool"
    tool_id: str
    snapshot: ToolSnapshot
    # With `removed` and `added` lines when the tool was approved before.
    lines: list[CodeLine]
    is_edit: bool
    # None: not tested.
    test: ToolTest | None = None


class AutomationReview(Model):
    kind: Literal["automation"] = "automation"
    automation_id: str
    snapshot: AutomationSnapshot
    # The tool's code, already approved.
    lines: list[CodeLine]


class CodeReview(Model):
    """Code to look at. Approving records nothing."""

    kind: Literal["code"] = "code"
    lines: list[CodeLine]


Review = Annotated[ToolReview | AutomationReview | CodeReview, Field(discriminator="kind")]
