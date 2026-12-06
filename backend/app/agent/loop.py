"""One agent turn: call the model, run the tools it asks for, repeat until it answers."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from app.db import threads
from app.db.database import Database
from app.llm.client import LLMProvider, LLMResponse

from .prompt import STEP_LIMIT, instructions
from .skills import loaded_skills
from .tools import AgentTool, ToolContext
from .user_tools import UserTools

# Receives the events streamed to the web app.
Emit = Callable[[dict[str, Any]], Awaitable[None]]

INTERRUPTED = "This tool call was interrupted before it finished."


def _function_calls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [i for i in items if i.get("type") == "function_call"]


def close_dangling_calls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give every function call an output; the API rejects a history without one."""
    answered = {i["call_id"] for i in items if i.get("type") == "function_call_output"}
    closed = []
    for item in items:
        closed.append(item)
        if item.get("type") == "function_call" and item["call_id"] not in answered:
            closed.append(
                {"type": "function_call_output", "call_id": item["call_id"], "output": INTERRUPTED}
            )
    return closed


async def run_turn(
    *,
    db: Database,
    llm: LLMProvider,
    thread_id: str,
    turn_id: str,
    message: str,
    tools: list[AgentTool],
    ctx: ToolContext,
    emit: Emit,
    max_steps: int,
    user_tools: UserTools | None = None,
) -> None:
    """Every item is saved as it happens, so a failed turn keeps what it did."""
    history = close_dangling_calls([i.item for i in await threads.list_items(db, thread_id)])

    async def add(items: list[dict[str, Any]]) -> None:
        await threads.add_items(db, thread_id, turn_id, items)
        history.extend(items)

    async def on_text(delta: str) -> None:
        await emit({"type": "text", "delta": delta})

    async def on_item(item: dict[str, Any], done: bool) -> None:
        # Hosted tools run on the provider's side mid-response; show them like any other.
        if item.get("type") != "web_search_call":
            return
        call_id = item.get("id", "")
        query = (item.get("action") or {}).get("query")
        arguments = json.dumps({"query": query}) if isinstance(query, str) else "{}"
        if not done:
            await emit({"type": "tool_call", "call_id": call_id, "name": "web_search", "arguments": arguments})
            return
        ok = item.get("status") != "failed"
        # The query is only known once the search finishes.
        await emit(
            {"type": "tool_result", "call_id": call_id, "ok": ok, "output": "", "arguments": arguments}
        )

    await add([{"role": "user", "content": message}])

    for _ in range(max_steps):
        # Rebuilt every step: a skill loaded in one step adds its tools to the next.
        by_name = {tool.name: tool for tool in tools}
        hosted: dict[str, dict[str, Any]] = {}
        skills = loaded_skills(history)
        step_ctx = replace(ctx, loaded_skills=frozenset(s.name for s in skills))
        for skill in skills:
            by_name.update({tool.name: tool for tool in skill.tools})
            hosted.update({h["type"]: h for h in skill.hosted_tools})
        # What the model is told about each tool it may call.
        definitions = [tool.definition() for tool in by_name.values()] + list(hosted.values())
        if user_tools:
            definitions += user_tools.definitions

        response = await llm.respond(
            instructions=instructions([s.name for s in skills]),
            input=list(history),
            tools=definitions,
            on_text=on_text,
            on_item=on_item,
        )
        await add(response.items)
        await _emit_context(emit, response)
        calls = _function_calls(response.items)
        if not calls:
            return

        outputs = []
        for call in calls:
            name, call_id = call["name"], call["call_id"]
            await emit(
                {"type": "tool_call", "call_id": call_id, "name": name, "arguments": call["arguments"]}
            )
            # User tools arrive with their namespace; agent tools have none.
            if name in by_name and not call.get("namespace"):
                ok, output = await by_name[name].call(step_ctx, call["arguments"])
            elif user_tools and user_tools.has(name):
                ok, output = await user_tools.call(name, call["arguments"], ask=ctx.ask_user)
            else:
                ok, output = False, f"no tool named {name!r}"
            outputs.append({"type": "function_call_output", "call_id": call_id, "output": output})
            await emit({"type": "tool_result", "call_id": call_id, "ok": ok, "output": output})
        await add(outputs)

    skills = [s.name for s in loaded_skills(history)]
    response = await llm.respond(
        instructions=instructions(skills) + STEP_LIMIT,
        input=list(history),
        tools=[],
        on_text=on_text,
        on_item=on_item,
    )
    await add(response.items)
    await _emit_context(emit, response)


async def _emit_context(emit: Emit, response: LLMResponse) -> None:
    """How big the thread's context is after this call."""
    tokens = response.usage.input_tokens + response.usage.output_tokens
    if tokens:
        await emit({"type": "context", "tokens": tokens})
