"""The only code that calls LLM providers."""

import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypedDict

from openai import AsyncOpenAI

from . import usage as usage_log
from .usage import Usage


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class LLMError(Exception):
    pass


@dataclass
class LLMResponse:
    # Output items as plain dicts, ready to send back as input.
    items: list[dict[str, Any]]
    text: str = ""
    usage: Usage = field(default_factory=Usage)


OnText = Callable[[str], Awaitable[None]]
# An output item as it starts (`done` False) and as it finishes (`done` True).
OnItem = Callable[[dict[str, Any], bool], Awaitable[None]]


class LLMProvider(Protocol):
    async def complete(
        self, *, instructions: str, messages: list[Message], schema: dict[str, Any] | None = None
    ) -> str:
        """With `schema` (a strict JSON Schema object), the reply is JSON matching it."""
        ...

    async def respond(
        self,
        *,
        instructions: str,
        input: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText | None = None,
        on_item: OnItem | None = None,
    ) -> LLMResponse:
        """One model call that may return tool calls. `on_text` and `on_item` get output as it
        streams."""
        ...


@asynccontextmanager
async def _reported(model: str) -> AsyncGenerator[dict[str, Usage], None]:
    """Reports the call's usage (set `box["usage"]`), duration and any error."""
    box = {"usage": Usage()}
    started = time.monotonic()
    error = None
    try:
        yield box
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        await usage_log.report(
            model, box["usage"], int((time.monotonic() - started) * 1000), error
        )


def _usage(raw: Any) -> Usage:
    if raw is None:
        return Usage()
    return Usage(
        input_tokens=raw.input_tokens,
        cached_input_tokens=raw.input_tokens_details.cached_tokens,
        output_tokens=raw.output_tokens,
        reasoning_tokens=raw.output_tokens_details.reasoning_tokens,
    )


class OpenAIProvider:
    def __init__(self, api_key: str, model: str):
        self._api_key = api_key
        self.model = model

    async def complete(
        self, *, instructions: str, messages: list[Message], schema: dict[str, Any] | None = None
    ) -> str:
        params: dict[str, Any] = {
            "model": self.model,
            "instructions": instructions,
            "input": messages,
            "store": False,
        }
        if schema is not None:
            params["text"] = {
                "format": {"type": "json_schema", "name": "result", "schema": schema, "strict": True}
            }
        async with _reported(self.model) as box, AsyncOpenAI(api_key=self._api_key) as client:
            response = await client.responses.create(**params)
            box["usage"] = _usage(response.usage)
        return response.output_text

    async def respond(
        self,
        *,
        instructions: str,
        input: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText | None = None,
        on_item: OnItem | None = None,
    ) -> LLMResponse:
        params: dict[str, Any] = {
            "model": self.model,
            "instructions": instructions,
            "input": input,
            "store": False,
            # Nothing is stored server-side, so reasoning must travel with the items.
            "include": ["reasoning.encrypted_content"],
            "stream": True,
        }
        if tools:
            params["tools"] = tools

        final = None
        async with _reported(self.model) as box, AsyncOpenAI(api_key=self._api_key) as client:
            stream = await client.responses.create(**params)
            async for event in stream:
                if event.type == "response.output_text.delta":
                    if on_text:
                        await on_text(event.delta)
                elif event.type in ("response.output_item.added", "response.output_item.done"):
                    if on_item:
                        item = event.item.model_dump(mode="json", exclude_none=True)
                        await on_item(item, event.type == "response.output_item.done")
                elif event.type in ("response.completed", "response.incomplete"):
                    final = event.response
                elif event.type == "response.failed":
                    box["usage"] = _usage(event.response.usage)
                    error = event.response.error
                    raise LLMError(error.message if error else "the model call failed")
                elif event.type == "error":
                    raise LLMError(event.message)
            if final is None:
                raise LLMError("the model stream ended without a response")
            box["usage"] = _usage(final.usage)

        return LLMResponse(
            items=[item.model_dump(mode="json", exclude_none=True) for item in final.output],
            text=final.output_text,
            usage=box["usage"],
        )


PROVIDERS: dict[str, type] = {"openai": OpenAIProvider}

# Secret each provider's API key is stored under.
API_KEY_SECRETS = {"openai": "openai_api_key"}


def get_provider(name: str, *, api_key: str, model: str) -> LLMProvider:
    if name not in PROVIDERS:
        raise ValueError(f"unknown LLM provider {name!r}")
    return PROVIDERS[name](api_key, model)
