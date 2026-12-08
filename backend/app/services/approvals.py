"""Asking the user to approve code tools and what they may do, and recording it. Only
answering a card records an approval. Cards are filled from what will run, never from
the model's words."""

import difflib
import json
from typing import Any

from app.db import approvals, automations, connections, tools
from app.db.database import Database, new_id
from app.models import (
    ApprovalDetail,
    ApprovalRequest,
    Automation,
    AutomationCreate,
    AutomationReview,
    CodeLine,
    CodeReview,
    Review,
    Tool,
    ToolCreate,
    ToolReview,
    ToolSnapshot,
    ToolTest,
)
from app.models.approval import call_fingerprint
from app.models.automation import CronSchedule, IntervalSchedule, OnChangeSchedule, Schedule
from app.models.cron import describe_cron
from app.models.tool import has_hidden_characters
from app.runtime import flows
from app.runtime.executor import uses_defaults

from .tools import check_definition


async def record(db: Database, review: Review, *, turn_id: str | None = None) -> None:
    """The user approved this card."""
    if isinstance(review, ToolReview):
        await approvals.add(db, review.tool_id, review.snapshot, turn_id=turn_id)
    elif isinstance(review, AutomationReview):
        await approvals.add(db, review.automation_id, review.snapshot, turn_id=turn_id)


# --- tools -----------------------------------------------------------------------


async def is_approved(db: Database, tool_id: str, tool: ToolCreate) -> bool:
    return await approvals.is_approved(db, tool_id, ToolSnapshot.of(tool))


async def tool_request(
    db: Database, tool_id: str, tool: ToolCreate, *, test: ToolTest | None = None
) -> ApprovalRequest:
    """The card asking to save `tool` as `tool_id` (a new id for a new tool). `test` is
    shown only if it ran exactly this code."""
    await check_definition(db, tool)
    snapshot = ToolSnapshot.of(tool)
    # Compares with what the user last approved, which may not be what is saved now.
    earlier = await approvals.list_for(db, tool_id)
    before = ToolSnapshot.model_validate(earlier[-1].snapshot) if earlier else None
    if test is not None and test.fingerprint != snapshot.fingerprint():
        test = None
    return ApprovalRequest(
        id=new_id(),
        title=f"Save changes to the tool {tool.name}?" if before else f"Save the tool {tool.name}?",
        summary=(
            "Check the code and what it may reach. It asks again before an automation uses it."
            if snapshot.hosts
            else "Check the code. Once approved, the agent and your automations can run it."
        ),
        details=await _details(db, snapshot, before),
        warning=_warning(snapshot),
        review=ToolReview(
            tool_id=tool_id,
            snapshot=snapshot,
            lines=_lines(before.source if before else None, snapshot.source),
            is_edit=before is not None,
            test=test,
        ),
    )


async def draft_request(
    db: Database, snapshot: ToolSnapshot, inputs: dict[str, Any]
) -> ApprovalRequest:
    """The card asking to run code that isn't saved."""
    once = any(m != "GET" for m in snapshot.methods)
    rows = await _rows(db, snapshot)
    rows["Inputs"] = _literal(inputs)
    return ApprovalRequest(
        id=new_id(),
        title="Run code once?" if once else "Run code?",
        summary=(
            "It runs one time with this access."
            if once
            else "Until this reply ends, the agent can change the code and test it again with this "
            "access and these inputs. Anything more asks again."
        ),
        details=[ApprovalDetail(label=k, value=v) for k, v in rows.items()],
        warning=_warning(snapshot),
        approve_label="Run",
        review=CodeReview(lines=_lines(None, snapshot.source)),
    )


async def call_request(
    db: Database, tool: Tool, inputs: dict[str, Any]
) -> tuple[ApprovalRequest, str] | None:
    """The card asking to call a networked code tool with inputs of the agent's choosing,
    and what approving it allows. None if the call needs no approval of its own."""
    if tool.kind != "code":
        return None
    snapshot = ToolSnapshot.of(tool)
    if not snapshot.hosts or uses_defaults(tool, inputs):
        return None
    rows = {"Sends": _literal(inputs), "To": ", ".join(snapshot.hosts)}
    rows["Secrets"] = await _secrets(db, snapshot)
    request = ApprovalRequest(
        id=new_id(),
        title=f"Run {tool.name} with these inputs?",
        summary="The tool can send these inputs to the places below. This is for one run.",
        details=[ApprovalDetail(label=k, value=v) for k, v in rows.items()],
        warning=_warning(snapshot),
        approve_label="Run",
        review=CodeReview(lines=_lines(None, snapshot.source)),
    )
    return request, call_fingerprint(tool.id, snapshot, inputs)


# --- automations -----------------------------------------------------------------


async def _code_tool(db: Database, data: AutomationCreate) -> Tool | None:
    tool = await tools.get_by_name(db, data.tool)
    return tool if tool is not None and tool.kind == "code" else None


async def automation_needs_approval(
    db: Database, automation_id: str, data: AutomationCreate
) -> bool:
    tool = await _code_tool(db, data)
    if tool is None:
        return False
    if not await is_approved(db, tool.id, tool):
        return True
    if not ToolSnapshot.of(tool).hosts:
        return False
    current = await flows.snapshot(db, automation_id, data, tool)
    return not await approvals.is_approved(db, automation_id, current)


async def waiting(db: Database) -> list[Automation]:
    """Automations that won't run until the user approves them. Updates their status."""
    found = []
    for automation in await automations.list_all(db):
        needed = await automation_needs_approval(db, automation.id, automation)
        if needed:
            found.append(automation)
        if needed and automation.status == "active":
            await automations.set_status(db, automation.id, "needs_approval")
        elif not needed and automation.status == "needs_approval":
            await automations.set_status(db, automation.id, "active")
    return found


async def automation_request(
    db: Database, automation_id: str, data: AutomationCreate
) -> ApprovalRequest | None:
    """The card asking to let an automation send data out. None if it needs none."""
    if not await automation_needs_approval(db, automation_id, data):
        return None
    tool = await _code_tool(db, data)
    tool_snapshot = ToolSnapshot.of(tool)
    if not await approvals.is_approved(db, tool.id, tool_snapshot):
        raise ValueError(
            f"the user has to approve the tool {tool.name!r} first; "
            "update_tool with changes {} asks them"
        )
    snapshot = await flows.snapshot(db, automation_id, data, tool)
    when = _when(data.schedule)
    rows = {
        "When": when,
        "Runs": tool.name,
        "Sends": _literal(data.inputs) if data.inputs else "The tool's saved inputs",
    }
    for key, writers in sorted(snapshot.origins.items()):
        rows[f"{_plain(key)} is"] = "; ".join(_origin(w) for w in writers) or "what you set by hand, or the time"
    rows["To"] = ", ".join(tool_snapshot.hosts)
    rows["Secrets"] = await _secrets(db, tool_snapshot)
    rows["Writes"] = _plain(data.output_key)
    sends = ", ".join(_plain(k) for k in sorted(flows.state_keys(data.inputs))) or "only fixed inputs"
    return ApprovalRequest(
        id=new_id(),
        title=f"Let the automation {_literal(data.name)} run?",
        summary=f"{when}, it sends {sends} to {rows['To']}, without asking each time.",
        details=[ApprovalDetail(label=k, value=v) for k, v in rows.items()],
        warning=_warning(tool_snapshot),
        review=AutomationReview(
            automation_id=automation_id,
            snapshot=snapshot,
            lines=_lines(None, tool_snapshot.source),
        ),
    )


TRANSFORM_TOOL = "llm_transform"


def transform_request(data: AutomationCreate) -> ApprovalRequest | None:
    """The card asking to create an automation that runs an LLM prompt. None for other tools."""
    if data.tool != TRANSFORM_TOOL:
        return None
    inputs = data.inputs
    when = _when(data.schedule)
    rows = {"When": when, "Prompt": _plain(str(inputs.get("prompt", "")))}
    reads = sorted(flows.state_keys(inputs.get("data")))
    rows["Reads"] = ", ".join(_plain(k) for k in reads) or (
        _literal(inputs["data"]) if inputs.get("data") is not None else "Nothing"
    )
    if inputs.get("fields"):
        rows["Fills in"] = ", ".join(_plain(k) for k in inputs["fields"])
    if inputs.get("max_chars"):
        rows["At most"] = f"{inputs['max_chars']} characters"
    rows["Writes"] = _plain(data.output_key)
    return ApprovalRequest(
        id=new_id(),
        title=f"Create the automation {_literal(data.name)}?",
        summary=f"{when}, an AI follows this prompt and saves the result to your dashboard.",
        details=[ApprovalDetail(label=k, value=v) for k, v in rows.items()],
        approve_label="Create",
    )


def _when(schedule: Schedule) -> str:
    if isinstance(schedule, IntervalSchedule):
        seconds = schedule.every_seconds
        for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
            if seconds % size == 0:
                count = seconds // size
                return f"Every {unit}" if count == 1 else f"Every {count} {unit}s"
        return f"Every {seconds} seconds"
    if isinstance(schedule, CronSchedule):
        return describe_cron(schedule.expression)
    if isinstance(schedule, OnChangeSchedule):
        return f"When {' or '.join(_plain(k) for k in schedule.keys)} changes"
    return "Only when run by hand"


def _origin(writer: dict[str, Any]) -> str:
    if "tool" in writer:
        return f"from {_plain(writer['tool'])} with {_literal(writer['inputs'])}"
    return f"left by {_plain(str(writer['source']))}"


def _plain(text: str) -> str:
    return json.dumps(text) if has_hidden_characters(text) or "\n" in text else text


# --- what a card shows -----------------------------------------------------------


async def _details(
    db: Database, snapshot: ToolSnapshot, before: ToolSnapshot | None
) -> list[ApprovalDetail]:
    now_rows = await _rows(db, snapshot)
    old_rows = await _rows(db, before) if before else now_rows
    return [
        ApprovalDetail(label=label, value=value, previous=old_rows[label] if old_rows[label] != value else None)
        for label, value in now_rows.items()
    ]


async def _rows(db: Database, snapshot: ToolSnapshot) -> dict[str, str]:
    rows = {"Reaches": ", ".join(snapshot.hosts) or "Nothing outside the dashboard"}
    rows["Network"] = "Internet and your local network" if snapshot.allow_local else "Internet only"
    rows["Methods"] = ", ".join(snapshot.methods)
    rows["Secrets"] = await _secrets(db, snapshot)
    rows["Inputs"] = _inputs(snapshot.input_schema)
    return rows


async def _secrets(db: Database, snapshot: ToolSnapshot) -> str:
    if not snapshot.secrets:
        return "None"
    names = {"url": "the URL", "query": "the query", "body": "the body"}
    places = ", ".join(["headers", *(names[p] for p in snapshot.secret_places)])
    connection = await connections.get(db, snapshot.connection_id) if snapshot.connection_id else None
    if connection is None:
        return f"{', '.join(snapshot.secrets)} (connection removed)"
    allowed = ", ".join(h for h in snapshot.hosts if h in connection.allowed_hosts) or "nowhere"
    return f"{', '.join(snapshot.secrets)} from {connection.display_name}, sent to {allowed} in {places}"


def _inputs(schema: dict[str, Any]) -> str:
    properties = schema.get("properties") or {}
    shown = [
        _literal(name)
        + (f" = {_literal(prop['default'])}" if isinstance(prop, dict) and "default" in prop else "")
        for name, prop in properties.items()
    ]
    return ", ".join(shown) or "None"


def _literal(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return json.dumps(value) if has_hidden_characters(text) else text


def _warning(snapshot: ToolSnapshot) -> str | None:
    warnings = []
    if snapshot.allow_local:
        warnings.append("It may reach other devices on your home network.")
    if changing := [m for m in snapshot.methods if m != "GET"]:
        warnings.append(f"It may change things, not just read them ({', '.join(changing)}).")
    if snapshot.secrets and snapshot.secret_places:
        warnings.append("It may send secrets outside of headers, where they are more easily logged or published.")
    return " ".join(warnings) or None


def _lines(before: str | None, after: str) -> list[CodeLine]:
    new = after.split("\n")
    if before is None:
        return [CodeLine(text=line) for line in new]
    old = before.split("\n")
    lines: list[CodeLine] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            lines += [CodeLine(text=line) for line in new[j1:j2]]
        else:
            lines += [CodeLine(kind="removed", text=line) for line in old[i1:i2]]
            lines += [CodeLine(kind="added", text=line) for line in new[j1:j2]]
    return lines
