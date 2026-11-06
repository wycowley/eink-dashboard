"""The scheduler loop: wakes every `tick_seconds`, runs automations that are due.

Started as a background task from `main.py`'s lifespan. `Runner` is shared with
the API so a manual "run now" and a scheduled run of the same automation never
overlap.
"""

import asyncio
import logging
from datetime import UTC, datetime

from app.db import automations
from app.db.database import Database
from app.models import Automation
from app.models.automation import IntervalSchedule, RunStatus

from .executor import DEFAULT_TIMEOUT_SECONDS, run_automation

log = logging.getLogger(__name__)


def is_due(automation: Automation, now: datetime) -> bool:
    if not automation.enabled or automation.status == "blocked":
        return False
    schedule = automation.schedule
    if not isinstance(schedule, IntervalSchedule):
        return False  # manual: only runs when triggered
    if automation.last_run_at is None:
        return True  # never run: run on the next tick
    elapsed = (now - automation.last_run_at).total_seconds()
    return elapsed >= schedule.every_seconds


class Runner:
    """Runs automations one at a time per automation (concurrently across them)."""

    def __init__(self, db: Database, *, timeout: float = DEFAULT_TIMEOUT_SECONDS):
        self.db = db
        self.timeout = timeout
        self._locks: dict[str, asyncio.Lock] = {}

    def is_running(self, automation_id: str) -> bool:
        lock = self._locks.get(automation_id)
        return lock is not None and lock.locked()

    async def run(self, automation: Automation) -> RunStatus:
        lock = self._locks.setdefault(automation.id, asyncio.Lock())
        async with lock:
            return await run_automation(self.db, automation, timeout=self.timeout)

    async def tick(self, now: datetime | None = None) -> list[str]:
        """Run every due automation once. Returns the ids that were run."""
        now = now or datetime.now(UTC)
        due = [
            a for a in await automations.list_all(self.db, enabled_only=True)
            if is_due(a, now) and not self.is_running(a.id)
        ]
        await asyncio.gather(*(self.run(a) for a in due))
        return [a.id for a in due]


async def scheduler_loop(runner: Runner, tick_seconds: float) -> None:
    log.info("scheduler started (tick every %gs)", tick_seconds)
    while True:
        try:
            await runner.tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            # e.g. a db error while listing automations: log it and try again next tick.
            log.exception("scheduler tick failed")
        await asyncio.sleep(tick_seconds)
