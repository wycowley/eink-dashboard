"""The only code that calls LLM providers."""

from typing import Literal, Protocol, TypedDict

from openai import AsyncOpenAI


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class LLMProvider(Protocol):
    async def complete(self, *, instructions: str, messages: list[Message]) -> str: ...


class OpenAIProvider:
    def __init__(self, api_key: str, model: str):
        self._api_key = api_key
        self.model = model

    async def complete(self, *, instructions: str, messages: list[Message]) -> str:
        async with AsyncOpenAI(api_key=self._api_key) as client:
            response = await client.responses.create(
                model=self.model, instructions=instructions, input=messages, store=False
            )
        return response.output_text


PROVIDERS: dict[str, type] = {"openai": OpenAIProvider}

# Secret each provider's API key is stored under.
API_KEY_SECRETS = {"openai": "openai_api_key"}


def get_provider(name: str, *, api_key: str, model: str) -> LLMProvider:
    if name not in PROVIDERS:
        raise ValueError(f"unknown LLM provider {name!r}")
    return PROVIDERS[name](api_key, model)
