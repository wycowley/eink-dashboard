"""Writing code tools. The user approves what a test may reach, and the exact code that
is saved."""

import json
from typing import Any

from pydantic import Field

from app.db import namespaces, tools
from app.db.database import new_id
from app.models import (
    CodeToolConfig,
    NamespaceCreate,
    TestedRequest,
    Tool,
    ToolCreate,
    ToolSnapshot,
    ToolTest,
)
from app.models.common import Model
from app.models.namespace import NAME_PATTERN
from app.runtime.executor import DraftRun, resolve_inputs, run_draft
from app.services import approvals
from app.services import tools as service
from app.tools.images import hide_images
from app.tools.schema import infer_schema, with_defaults

from .base import AgentTool, ToolContext, ask

PREVIEW_CHARS = 6_000


def preview(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(hide_images(value), default=str)
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + " [truncated]"


class _Code(Model):
    source: str = Field(description="Python defining `async def run(inputs, ctx)`.")
    hosts: list[str] = Field(
        default_factory=list,
        description='Every host it fetches from, e.g. ["api.wmata.com"]. Empty for no network.',
    )
    methods: list[str] = Field(default_factory=lambda: ["GET"])
    allow_local: bool = Field(
        default=False, description="Its hosts are devices on the user's home network."
    )
    secret_places: list[str] = Field(
        default_factory=list,
        description='Where secrets go besides headers: "url", "query" or "body". Only if the API needs it.',
    )
    secrets: list[str] = Field(default_factory=list, description="Secret names it uses.")
    connection_id: str | None = Field(
        default=None, description="The connection whose secrets it uses."
    )
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}},
        description="JSON Schema object: describe every input, with a `default` where there "
        "is a sensible one.",
    )

    def config(self) -> dict[str, Any]:
        fields = CodeToolConfig.model_fields.keys()
        return CodeToolConfig.model_validate(self.model_dump(include=set(fields))).model_dump()

    def tool(self, **fields: Any) -> ToolCreate:
        return ToolCreate(
            kind="code",
            config=self.config(),
            secrets=self.secrets,
            connection_id=self.connection_id,
            input_schema=self.input_schema,
            **fields,
        )


class TestCodeInput(_Code):
    inputs: dict[str, Any] = Field(
        default_factory=dict,
        description='Test inputs. To pass a state value use {"$state": key} instead of copying it.',
    )


class CreateCodeToolInput(_Code):
    name: str = Field(pattern=NAME_PATTERN, description='e.g. "wmata_next_trains".')
    description: str = Field(
        description="What it does and when to use it, for search. One or two sentences."
    )
    namespace: str = Field(
        pattern=NAME_PATTERN, description='The service it belongs to, e.g. "wmata".'
    )
    namespace_description: str | None = Field(
        default=None,
        description="Required when the namespace is new: one sentence about the service.",
    )
    output_schema: dict[str, Any] = Field(
        default_factory=dict,
        description="The output_schema test_code returned, with descriptions added.",
    )


async def _run_once(ctx: ToolContext, data: TestCodeInput) -> tuple[ToolCreate, DraftRun] | str:
    """Runs the code, asking first if it reaches the network. The run, or the answer to
    a card that wasn't approved."""
    draft = data.tool(name="draft", description="", namespace_id="")
    await service.check_definition(ctx.db, draft)
    snapshot = ToolSnapshot.of(draft)
    if not ctx.drafts.allows(snapshot, data.inputs):
        answer = await ask(ctx, await approvals.draft_request(ctx.db, snapshot, data.inputs))
        if answer != "approved":
            return answer
        ctx.drafts.allow(snapshot, data.inputs)
    run = await run_draft(
        ctx.db,
        CodeToolConfig.model_validate(draft.config),
        await resolve_inputs(ctx.db, data.inputs),
        input_schema=draft.input_schema,
        secrets=draft.secrets,
        connection_id=draft.connection_id,
    )
    return draft, run


def _described(run: DraftRun) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": run.ok,
        "requests": [
            {"method": r.method, "url": r.url, "status": r.status, "error": r.error}
            for r in run.requests
        ],
    }
    if run.ok:
        result["output"] = preview(run.output)
    else:
        result["error"] = run.error
    if run.logs:
        result["printed"] = preview(run.logs)
    return result


async def _test_code(ctx: ToolContext, data: TestCodeInput) -> dict[str, Any]:
    ran = await _run_once(ctx, data)
    if isinstance(ran, str):
        return {"result": ran}
    draft, run = ran
    ctx.drafts.tests[ToolSnapshot.of(draft).fingerprint()] = _test(draft, data.inputs, run)
    result = _described(run)
    if run.ok:
        result["output_schema"] = infer_schema(run.output)
    return result


async def _run_code(ctx: ToolContext, data: TestCodeInput) -> dict[str, Any]:
    ran = await _run_once(ctx, data)
    return {"result": ran} if isinstance(ran, str) else _described(ran[1])


def _test(draft: ToolCreate, inputs: dict[str, Any], run: DraftRun) -> ToolTest:
    return ToolTest(
        fingerprint=ToolSnapshot.of(draft).fingerprint(),
        ok=run.ok,
        inputs=preview(with_defaults(inputs, draft.input_schema)),
        output=preview(run.output) if run.ok else run.error or "",
        logs=preview(run.logs),
        requests=[
            TestedRequest(method=r.method, url=r.url, status=r.status, error=r.error)
            for r in run.requests
        ],
    )


async def _create(ctx: ToolContext, data: CreateCodeToolInput) -> dict[str, Any]:
    if await tools.get_by_name(ctx.db, data.name) is not None:
        raise ValueError(f"a tool named {data.name!r} already exists; change it with update_tool")
    namespace = await namespaces.get_by_name(ctx.db, data.namespace)
    if namespace is None and not data.namespace_description:
        raise ValueError(f"namespace {data.namespace!r} is new: give namespace_description")
    tool = data.tool(
        name=data.name,
        description=data.description,
        namespace_id=namespace.id if namespace else "",
        output_schema=data.output_schema,
    )
    tool_id = new_id()
    answer = await ask_to_save(ctx, tool_id, tool)
    if answer != "approved":
        return {"result": answer}
    if namespace is None:
        namespace = await service.create_namespace(
            ctx.db,
            NamespaceCreate(name=data.namespace, description=data.namespace_description),
            journal=ctx.journal,
        )
    saved = await service.create(
        ctx.db,
        tool.model_copy(update={"namespace_id": namespace.id}),
        tool_id=tool_id,
        journal=ctx.journal,
    )
    return {"result": "saved", "name": saved.name}


async def ask_to_save(ctx: ToolContext, tool_id: str, tool: ToolCreate) -> str:
    """"approved" if the user has approved exactly this code, asking if they haven't."""
    if await approvals.is_approved(ctx.db, tool_id, tool):
        return "approved"
    test = ctx.drafts.tests.get(ToolSnapshot.of(tool).fingerprint())
    return await ask(ctx, await approvals.tool_request(ctx.db, tool_id, tool, test=test))


async def update_code_tool(ctx: ToolContext, tool: Tool, changed: ToolCreate) -> dict[str, Any]:
    await service.check_update(ctx.db, tool, changed)
    if changed.name != tool.name and await tools.get_by_name(ctx.db, changed.name) is not None:
        raise ValueError(f"a tool named {changed.name!r} already exists")
    answer = await ask_to_save(ctx, tool.id, changed)
    if answer != "approved":
        return {"result": answer}
    saved = await service.update(ctx.db, tool.id, changed, journal=ctx.journal)
    result: dict[str, Any] = {"result": "saved", "name": saved.name}
    if names := await waiting_for_approval(ctx):
        result["automations_waiting_for_approval"] = names
    return result


async def waiting_for_approval(ctx: ToolContext) -> list[dict[str, str]]:
    return [{"id": a.id, "name": a.name} for a in await approvals.waiting(ctx.db)]


CODE_TOOLS = [
    AgentTool(
        name="test_code",
        description=(
            "Run code once without saving it. The user approves what it may reach the first "
            "time in a reply, and again for new access or inputs. Returns ok, the output and "
            "an inferred output_schema or the error, each request it made, and what it "
            "printed; or result: declined or timed_out."
        ),
        input_model=TestCodeInput,
        handler=_test_code,
    ),
    AgentTool(
        name="create_code_tool",
        description=(
            "Save tested code as a tool. The user reviews the exact code first; pass the same "
            "code, access and input_schema as the test, or the card says it wasn't tested. "
            "Creates its namespace if new. Returns result: saved, declined or timed_out."
        ),
        input_model=CreateCodeToolInput,
        handler=_create,
    ),
]

RUN_CODE = AgentTool(
    name="run_code",
    description=(
        "Run Python once to work something out, e.g. a calculation, date math or reshaping "
        "state; nothing is saved (to save a tool, use the integrations skill). Code without "
        "hosts runs right away; the user approves code that reaches the network. Returns ok, "
        "the output or the error, each request it made, and what it printed; or result: "
        "declined or timed_out."
    ),
    input_model=TestCodeInput,
    handler=_run_code,
)
