"""Scheduler loop (interval automations) and Runner (runs + on_change triggers)."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from app.db import automations, runs
from app.db import settings as settings_repo
from app.db.database import Database
from app.models import Automation
from app.models.automation import CronSchedule, IntervalSchedule
from app.models.cron import parse_cron
from app.models.run import RunTrigger

from .clock import write_time
from .executor import DEFAULT_TIMEOUT_SECONDS, RunResult, run_automation
from .triggers import watches

log = logging.getLogger(__name__)


def is_due(automation: Automation, now: datetime, *, quiet: bool = False) -> bool:
    """Whether `automation` should run at `now`.

    `CronSchedule` is evaluated in local time (`now.astimezone()` when `now` is tz-aware)
    and fires at most once per matching minute slot. During quiet hours interval
    automations wait; they catch up once it ends.
    """
    if not automation.enabled or automation.status == "blocked":
        return False
    schedule = automation.schedule
    if isinstance(schedule, CronSchedule):
        local = now.astimezone() if now.tzinfo else now
        slot = local.replace(second=0, microsecond=0)
        if not parse_cron(schedule.expression).matches(slot):
            return False
        if automation.last_run_at is None:
            return True
        last = (
            automation.last_run_at.astimezone(slot.tzinfo)
            if slot.tzinfo
            else automation.last_run_at.replace(tzinfo=None)
        )
        return last < slot
    if not isinstance(schedule, IntervalSchedule) or quiet:
        return False
    if automation.last_run_at is None:
        return True
    elapsed = (now - automation.last_run_at).total_seconds()
    return elapsed >= schedule.every_seconds


def can_trigger(automation: Automation) -> bool:
    return automation.enabled and automation.status != "blocked"


class Runner:
    """One run at a time per automation. Shared with the API."""

    def __init__(
        self, db: Database, *, timeout: float = DEFAULT_TIMEOUT_SECONDS, keep_runs_days: int = 7
    ):
        self.db = db
        self.timeout = timeout
        self.keep_runs_days = keep_runs_days
        self._locks: dict[str, asyncio.Lock] = {}
        # Triggered runs waiting for the lock; repeat triggers fold into them.
        self._queued: set[str] = set()
        self._tasks: set[asyncio.Task] = set()

    def is_running(self, automation_id: str) -> bool:
        lock = self._locks.get(automation_id)
        return lock is not None and lock.locked()

    @asynccontextmanager
    async def hold(self, automation_id: str) -> AsyncGenerator[None, None]:
        """Wait for a run in progress to finish, and keep new runs waiting until exit."""
        async with self._locks.setdefault(automation_id, asyncio.Lock()):
            yield

    async def run(self, automation: Automation, triggered_by: RunTrigger = "manual") -> RunResult:
        async with self._locks.setdefault(automation.id, asyncio.Lock()):
            result = await run_automation(
                self.db, automation, timeout=self.timeout, triggered_by=triggered_by
            )
        if result.changed:
            await self.notify_changed([automation.output_key])
        return result

    async def notify_changed(self, keys: list[str]) -> list[str]:
        """Start automations watching any of `keys` in the background."""
        started = []
        for a in await automations.list_all(self.db, enabled_only=True):
            if can_trigger(a) and any(watches(a, k) for k in keys):
                self.trigger(a.id)
                started.append(a.id)
        return started

    def trigger(self, automation_id: str) -> None:
        if automation_id in self._queued:
            return
        self._queued.add(automation_id)
        task = asyncio.create_task(self._run_triggered(automation_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_triggered(self, automation_id: str) -> None:
        try:
            async with self._locks.setdefault(automation_id, asyncio.Lock()):
                # Triggers after this point queue another run.
                self._queued.discard(automation_id)
                automation = await automations.get(self.db, automation_id)
                if automation is None or not can_trigger(automation):
                    return
                result = await run_automation(
                    self.db, automation, timeout=self.timeout, triggered_by="on_change"
                )
            if result.changed:
                await self.notify_changed([automation.output_key])
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("triggered run of automation %s failed", automation_id)
        finally:
            self._queued.discard(automation_id)

    async def drain(self) -> None:
        """Wait for all triggered runs, including ones they trigger."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def tick(self, now: datetime | None = None) -> list[str]:
        """Returns the ids that were run."""
        now = now or datetime.now(UTC)
        quiet = (await settings_repo.quiet_hours(self.db)).contains(now.astimezone())
        due = [
            a for a in await automations.list_all(self.db, enabled_only=True)
            if is_due(a, now, quiet=quiet) and not self.is_running(a.id)
        ]
        await asyncio.gather(*(self.run(a, "schedule") for a in due))
        return [a.id for a in due]

    async def prune_runs(self) -> None:
        await runs.prune(self.db, keep_days=self.keep_runs_days)


async def scheduler_loop(
    runner: Runner, tick_seconds: float, on_minute: Callable[[], None] | None = None
) -> None:
    """`on_minute` is called once the minute's time state is written and due automations ran."""
    log.info("scheduler started (tick every %gs)", tick_seconds)
    last_minute = None
    while True:
        new_minute = False
        try:
            local = datetime.now().replace(second=0, microsecond=0)
            if local != last_minute:
                if last_minute is None or local.minute == 0:
                    await runner.prune_runs()
                changed = await write_time(runner.db, local)
                last_minute = local
                new_minute = True
                await runner.notify_changed(changed)
            await runner.tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("scheduler tick failed")
        if new_minute and on_minute is not None:
            on_minute()
        await asyncio.sleep(tick_seconds)
