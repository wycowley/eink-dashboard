import pytest

from app.db import connections, secrets, tools
from app.llm import client
from app.models import ConnectionCreate
from app.runtime.executor import ToolError, call_tool
from app.tools.builtin import llm_transform


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def complete(self, *, instructions, messages):
        self.calls.append({"instructions": instructions, "messages": list(messages)})
        return self.replies.pop(0)


@pytest.fixture
def fake_llm(monkeypatch):
    def install(*replies):
        llm = FakeLLM(replies)

        def get_provider(name, *, api_key, model):
            llm.provider, llm.api_key, llm.model = name, api_key, model
            return llm

        monkeypatch.setattr(llm_transform, "get_provider", get_provider)
        return llm

    return install


async def _link_openai_key(db, key="sk-test"):
    conn = await connections.create(
        db, ConnectionCreate(type="api_key", provider="openai", display_name="OpenAI")
    )
    await secrets.set(db, conn.id, "openai_api_key", key)
    await tools.set_connection(db, "llm_transform", conn.id)


async def test_transform_sends_prompt_and_data(db, fake_llm):
    llm = fake_llm("  Two new emails.  ")
    await _link_openai_key(db)

    out = await call_tool(
        db, "llm_transform", {"prompt": "Summarize.", "data": [{"subject": "Hi"}]}
    )

    assert out == {"text": "Two new emails."}
    assert (llm.provider, llm.api_key, llm.model) == ("openai", "sk-test", "gpt-5.6-luna")
    assert "Task: Summarize." in llm.calls[0]["instructions"]
    assert "at most" not in llm.calls[0]["instructions"]
    assert len(llm.calls[0]["messages"]) == 1
    assert '"subject": "Hi"' in llm.calls[0]["messages"][0]["content"]


async def test_string_data_is_passed_as_is(db, fake_llm):
    llm = fake_llm("ok")
    await _link_openai_key(db)
    await call_tool(db, "llm_transform", {"prompt": "Shorten.", "data": "raw text"})
    assert llm.calls[0]["messages"] == [{"role": "user", "content": "raw text"}]


async def test_too_long_answer_is_sent_back_and_retried(db, fake_llm):
    llm = fake_llm("x" * 50, "fits now")
    await _link_openai_key(db)

    out = await call_tool(db, "llm_transform", {"prompt": "P", "data": 1, "max_chars": 20})

    assert out == {"text": "fits now"}
    assert "at most 20 characters" in llm.calls[0]["instructions"]
    assert llm.calls[1]["messages"] == [
        {"role": "user", "content": "1"},
        {"role": "assistant", "content": "x" * 50},
        {
            "role": "user",
            "content": "The previous answer was too long (50 characters). "
            "You need to keep the response to a max of 20 characters.",
        },
    ]


async def test_still_too_long_after_retries_fails(db, fake_llm):
    llm = fake_llm("x" * 30, "y" * 25, "z" * 21)
    await _link_openai_key(db)

    with pytest.raises(ToolError, match="still 21 characters .max 20. after 3 attempts"):
        await call_tool(db, "llm_transform", {"prompt": "P", "max_chars": 20})
    assert len(llm.calls) == 3 and len(llm.calls[2]["messages"]) == 5


async def test_max_chars_within_limit_makes_one_call(db, fake_llm):
    llm = fake_llm("short")
    await _link_openai_key(db)
    out = await call_tool(db, "llm_transform", {"prompt": "P", "max_chars": 20})
    assert out == {"text": "short"} and len(llm.calls) == 1


async def test_needs_openai_connection(db, fake_llm):
    fake_llm("unused")
    with pytest.raises(ToolError, match="no connection"):
        await call_tool(db, "llm_transform", {"prompt": "P"})


async def test_invalid_inputs(db, fake_llm):
    fake_llm("unused")
    await _link_openai_key(db)
    with pytest.raises(ToolError, match="prompt"):
        await call_tool(db, "llm_transform", {"data": 1})
    with pytest.raises(ToolError, match="max_chars"):
        await call_tool(db, "llm_transform", {"prompt": "P", "max_chars": 0})


def test_unknown_provider():
    with pytest.raises(ValueError, match="unknown LLM provider"):
        client.get_provider("nope", api_key="k", model="m")
