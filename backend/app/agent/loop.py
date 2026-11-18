"""One agent turn: call the model, run the tools it asks for, repeat until it answers."""

from collections.abc import Awaitable, Callable
from typing import Any

from app.db import threads
from app.db.database import Database
from app.llm.client import LLMProvider

from .prompt import INSTRUCTIONS, STEP_LIMIT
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

    await add([{"role": "user", "content": message}])

    for _ in range(max_steps):
        # Rebuilt every step: a skill loaded in one step adds its tools to the next.
        by_name = {tool.name: tool for tool in tools}
        hosted: dict[str, dict[str, Any]] = {}
        for skill in loaded_skills(history):
            by_name.update({tool.name: tool for tool in skill.tools})
            hosted.update({h["type"]: h for h in skill.hosted_tools})
        # What the model is told about each tool it may call.
        definitions = [tool.definition() for tool in by_name.values()] + list(hosted.values())
        if user_tools:
            definitions += user_tools.definitions

        response = await llm.respond(
            instructions=INSTRUCTIONS, input=list(history), tools=definitions, on_text=on_text
        )
        await add(response.items)
        for item in response.items:
            # Hosted tools ran on the provider's side; show them like any other.
            if item.get("type") == "web_search_call":
                call_id = item.get("id", "")
                await emit(
                    {"type": "tool_call", "call_id": call_id, "name": "web_search", "arguments": "{}"}
                )
                ok = item.get("status") != "failed"
                await emit({"type": "tool_result", "call_id": call_id, "ok": ok, "output": ""})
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
                ok, output = await by_name[name].call(ctx, call["arguments"])
            elif user_tools and user_tools.has(name):
                ok, output = await user_tools.call(name, call["arguments"])
            else:
                ok, output = False, f"no tool named {name!r}"
            outputs.append({"type": "function_call_output", "call_id": call_id, "output": output})
            await emit({"type": "tool_result", "call_id": call_id, "ok": ok, "output": output})
        await add(outputs)

    response = await llm.respond(
        instructions=INSTRUCTIONS + STEP_LIMIT, input=list(history), tools=[], on_text=on_text
    )
    await add(response.items)
