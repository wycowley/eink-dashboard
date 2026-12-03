from datetime import datetime, timedelta

import pytest

from app.db import automations
from app.models import AutomationCreate, CronSchedule
from app.models.cron import describe_cron, parse_cron
from app.runtime.scheduler import is_due
from app.services.approvals import _when


def _local(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> datetime:
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, hour, minute, second, tzinfo=tz)


def test_parse_cron_valid():
    c = parse_cron("*/15 7-9 * JAN-MAR mon-fri")
    assert c.minutes == frozenset({0, 15, 30, 45})
    assert c.hours == frozenset({7, 8, 9})
    assert c.months == frozenset({1, 2, 3})
    assert c.dows == frozenset({1, 2, 3, 4, 5})

    sun0 = parse_cron("0 8 * * 0")
    sun7 = parse_cron("0 8 * * 7")
    sun_name = parse_cron("0 8 * * SUN")
    assert sun0.dows == frozenset({0})
    assert sun7.dows == frozenset({0})
    assert sun_name.dows == frozenset({0})


@pytest.mark.parametrize(
    "expr",
    [
        "",
        "* * * *",
        "* * * * * *",
        "60 * * * *",
        "* 24 * * *",
        "* * 0 * *",
        "* * * 13 *",
        "* * * * 8",
        "10-5 * * * *",
        "*/0 * * * *",
        "foo * * * *",
    ],
)
def test_parse_cron_invalid(expr):
    with pytest.raises(ValueError):
        parse_cron(expr)
    with pytest.raises(ValueError):
        CronSchedule(expression=expr)


def test_cron_matches_and_dom_dow_or_rule():
    # 2026-12-02 is a Wednesday (cron dow = 3).
    wed_morning = _local(2026, 12, 2, 7, 30)
    sat_morning = _local(2026, 12, 5, 7, 30)
    sun_morning = _local(2026, 12, 6, 7, 30)

    weekdays = parse_cron("30 7 * * 1-5")
    assert weekdays.matches(wed_morning)
    assert not weekdays.matches(sat_morning)

    sundays = parse_cron("30 7 * * 7")
    assert sundays.matches(sun_morning)
    assert not sundays.matches(wed_morning)

    # Standard cron: when both dom and dow are non-wildcard, either matching triggers.
    either = parse_cron("30 7 15 * 3")
    assert either.matches(wed_morning)  # dow=3 matches
    assert either.matches(_local(2026, 12, 15, 7, 30))  # dom=15 (Tuesday) matches
    assert not either.matches(_local(2026, 12, 14, 7, 30))


def test_describe_cron():
    assert describe_cron("0 7 * * *") == "Every day at 7:00 AM"
    assert describe_cron("30 20 * * 1-5") == "Weekdays at 8:30 PM"
    assert describe_cron("0 9 * * 0,6") == "Weekends at 9:00 AM"
    assert describe_cron("0 12 * * 0") == "Sundays at 12:00 PM"
    assert describe_cron("*/15 * * * *") == "Every 15 min"
    assert describe_cron("*/10 7-9 * * 1-5") == "Every 10 min, 7 AM–9 AM on weekdays"
    assert describe_cron("0 */2 * * *") == "Every 2 hours"
    assert describe_cron("15 8 1 * *") == "15 8 1 * *"


async def test_is_due_cron(db):
    a = await automations.create(
        db,
        AutomationCreate(
            name="brief",
            schedule=CronSchedule(expression="0 7 * * 1-5"),
            tool="weather",
            inputs={"location": "Provo"},
            output_key="weather.brief",
        ),
    )

    # Wednesday 7:00:00 and 7:00:35 -> matches slot 07:00.
    slot_start = _local(2026, 12, 2, 7, 0, 0)
    slot_mid = _local(2026, 12, 2, 7, 0, 35)
    assert is_due(a, slot_start)

    # Once run within this minute, does not double-fire in the same minute.
    ran_this_min = a.model_copy(update={"last_run_at": slot_start})
    assert not is_due(ran_this_min, slot_mid)

    # Does not fire at 7:01 even if it hasn't run before.
    assert not is_due(a, _local(2026, 12, 2, 7, 1, 0))

    # Next day (Thursday 7:00) -> due again.
    next_day = slot_start + timedelta(days=1)
    assert is_due(ran_this_min, next_day)

    # Saturday 7:00 -> not due (weekdays only).
    assert not is_due(ran_this_min, _local(2026, 12, 5, 7, 0, 0))

    # Disabled or blocked -> not due.
    assert not is_due(a.model_copy(update={"enabled": False}), slot_start)
    assert not is_due(a.model_copy(update={"status": "blocked"}), slot_start)


def test_approval_when_formats_cron():
    assert _when(CronSchedule(expression="0 7 * * 1-5")) == "Weekdays at 7:00 AM"
