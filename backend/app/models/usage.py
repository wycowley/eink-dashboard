"""LLM token usage and cost."""

from .common import Model


class UsageTotals(Model):
    calls: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    # Sum over priced calls; None when none of them had a price.
    cost_usd: float | None = None
    # Calls to a model with no configured price, left out of `cost_usd`.
    unpriced_calls: int = 0


class DayUsage(UsageTotals):
    day: str  # YYYY-MM-DD, UTC
    source: str


class AutomationUsage(UsageTotals):
    automation_id: str
    # None if the automation has been deleted.
    automation_name: str | None = None


class UsageSummary(Model):
    days: int
    totals: UsageTotals
    by_day: list[DayUsage]
    by_automation: list[AutomationUsage]
