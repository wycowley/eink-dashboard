"""Token usage: every provider call is recorded here, tagged with who made it."""

import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal, Protocol

from app.db import llm_calls
from app.db.database import Database

log = logging.getLogger(__name__)

Source = Literal["agent", "automation", "other"]


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    # Part of input_tokens.
    cached_input_tokens: int = 0
    output_tokens: int = 0
    # Part of output_tokens.
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class Caller:
    source: Source = "other"
    thread_id: str | None = None
    turn_id: str | None = None
    automation_id: str | None = None
    run_id: str | None = None


class Price(Protocol):
    """USD per million tokens."""

    input: float
    cached_input: float | None
    output: float


_db: Database | None = None
_prices: Mapping[str, Price] = {}
_caller: ContextVar[Caller] = ContextVar("llm_caller", default=Caller())


def configure(db: Database | None, prices: Mapping[str, Price]) -> None:
    """Called at startup. Until then (and after `None`), calls aren't recorded."""
    global _db, _prices
    _db, _prices = db, prices


@contextmanager
def calling_as(caller: Caller) -> Generator[None, None, None]:
    """Attribute LLM calls made inside the block (and tasks it starts) to `caller`."""
    token = _caller.set(caller)
    try:
        yield
    finally:
        _caller.reset(token)


async def report(model: str, usage: Usage, duration_ms: int, error: str | None = None) -> None:
    """Never raises: a failed write must not fail the LLM call."""
    if _db is None:
        return
    caller = _caller.get()
    try:
        await llm_calls.record(
            _db,
            source=caller.source,
            thread_id=caller.thread_id,
            turn_id=caller.turn_id,
            automation_id=caller.automation_id,
            run_id=caller.run_id,
            model=model,
            input_tokens=usage.input_tokens,
            cached_input_tokens=usage.cached_input_tokens,
            output_tokens=usage.output_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            duration_ms=duration_ms,
            cost_usd=cost_usd(usage, _prices.get(model)),
            error=error,
        )
    except Exception:
        log.exception("couldn't record LLM usage")


def cost_usd(usage: Usage, price: Price | None) -> float | None:
    """None when the model has no price configured."""
    if price is None:
        return None
    cached_price = price.input if price.cached_input is None else price.cached_input
    uncached = usage.input_tokens - usage.cached_input_tokens
    total = (
        uncached * price.input
        + usage.cached_input_tokens * cached_price
        + usage.output_tokens * price.output
    )
    return total / 1_000_000
