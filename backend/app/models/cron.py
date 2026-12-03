"""Standard 5-field cron parser and plain-English formatter.

Fields: `minute hour day_of_month month day_of_week` (evaluated in local time).
Day of week accepts 0 or 7 for Sunday (1..6 are Mon..Sat) and case-insensitive
names SUN..SAT; month accepts 1..12 and JAN..DEC.
"""

from dataclasses import dataclass
from datetime import datetime

_MONTH_NAMES = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

_DOW_NAMES = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
}

_DOW_PLURAL = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"]
_DOW_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


@dataclass(frozen=True)
class ParsedCron:
    minutes: frozenset[int]
    hours: frozenset[int]
    doms: frozenset[int]
    months: frozenset[int]
    dows: frozenset[int]
    dom_wild: bool
    dow_wild: bool

    def matches(self, dt: datetime) -> bool:
        """True if `dt` (to the minute) matches this schedule."""
        if dt.minute not in self.minutes or dt.hour not in self.hours or dt.month not in self.months:
            return False
        # Python weekday() is 0=Mon..6=Sun; cron dow is 0=Sun..6=Sat.
        dow = (dt.weekday() + 1) % 7
        if not self.dom_wild and not self.dow_wild:
            return dt.day in self.doms or dow in self.dows
        return dt.day in self.doms and dow in self.dows


def _parse_atom(token: str, lo: int, hi: int, names: dict[str, int] | None) -> int:
    low = token.lower()
    if names and low in names:
        return names[low]
    if not token.isdigit():
        raise ValueError(f"invalid cron value {token!r}")
    val = int(token)
    if not (lo <= val <= hi):
        raise ValueError(f"cron value {val} out of range {lo}..{hi}")
    return val


def _parse_field(
    field: str,
    lo: int,
    hi: int,
    *,
    names: dict[str, int] | None = None,
    wrap_seven: bool = False,
) -> tuple[frozenset[int], bool]:
    if not field:
        raise ValueError("empty cron field")
    is_wild = field == "*"
    values: set[int] = set()
    for part in field.split(","):
        if not part:
            raise ValueError(f"empty item in cron field {field!r}")
        if "/" in part:
            base, step_str, *rest = part.split("/")
            if rest or not step_str.isdigit():
                raise ValueError(f"invalid step in cron field {part!r}")
            step = int(step_str)
            if step < 1:
                raise ValueError(f"cron step must be >= 1, got {step}")
        else:
            base, step = part, 1

        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a, b, *rest = base.split("-")
            if rest or not a or not b:
                raise ValueError(f"invalid range in cron field {part!r}")
            start = _parse_atom(a, lo, hi, names)
            end = _parse_atom(b, lo, hi, names)
            if start > end:
                raise ValueError(f"cron range start > end in {part!r}")
        else:
            start = _parse_atom(base, lo, hi, names)
            end = hi if "/" in part else start

        for v in range(start, end + 1, step):
            values.add(0 if (wrap_seven and v == 7) else v)

    return frozenset(values), is_wild


def parse_cron(expression: str) -> ParsedCron:
    """Parse a standard 5-field cron expression (`min hour dom month dow`)."""
    if not isinstance(expression, str):
        raise ValueError("cron expression must be a string")
    parts = expression.split()
    if len(parts) != 5:
        raise ValueError(f"cron expression must have 5 fields (min hour dom month dow), got {len(parts)}")
    minutes, _ = _parse_field(parts[0], 0, 59)
    hours, _ = _parse_field(parts[1], 0, 23)
    doms, dom_wild = _parse_field(parts[2], 1, 31)
    months, _ = _parse_field(parts[3], 1, 12, names=_MONTH_NAMES)
    dows, dow_wild = _parse_field(parts[4], 0, 7, names=_DOW_NAMES, wrap_seven=True)
    return ParsedCron(
        minutes=minutes,
        hours=hours,
        doms=doms,
        months=months,
        dows=dows,
        dom_wild=dom_wild,
        dow_wild=dow_wild,
    )


def _format_time(hour: int, minute: int) -> str:
    period = "AM" if hour < 12 else "PM"
    h12 = hour % 12 or 12
    return f"{h12}:{minute:02d} {period}"


def _format_hour(hour: int) -> str:
    period = "AM" if hour < 12 else "PM"
    h12 = hour % 12 or 12
    return f"{h12} {period}"


def _dow_label(dows: frozenset[int], dow_wild: bool) -> str | None:
    if dow_wild or dows == frozenset(range(7)):
        return "Every day"
    if dows == frozenset({1, 2, 3, 4, 5}):
        return "Weekdays"
    if dows == frozenset({0, 6}):
        return "Weekends"
    if len(dows) == 1:
        return _DOW_PLURAL[next(iter(dows))]
    ordered = sorted(dows, key=lambda d: (d - 1) % 7)
    return ", ".join(_DOW_SHORT[d] for d in ordered)


def _step_value(field: str, max_val: int) -> int | None:
    if not field.startswith("*/"):
        return None
    step_str = field[2:]
    if not step_str.isdigit():
        return None
    step = int(step_str)
    return step if 1 <= step <= max_val else None


def describe_cron(expression: str) -> str:
    """Format common 5-field cron expressions in plain English, falling back to the raw string."""
    cleaned = " ".join(expression.split())
    try:
        parsed = parse_cron(cleaned)
    except ValueError:
        return expression

    min_field, hour_field, dom_field, month_field, _ = cleaned.split()
    if dom_field != "*" or month_field != "*":
        return cleaned

    day_label = _dow_label(parsed.dows, parsed.dow_wild)
    if day_label is None:
        return cleaned

    # Specific time: e.g. "0 7 * * *" or "30 8 * * 1-5"
    if len(parsed.minutes) == 1 and len(parsed.hours) == 1:
        h = next(iter(parsed.hours))
        m = next(iter(parsed.minutes))
        return f"{day_label} at {_format_time(h, m)}"

    # Every N minutes
    if (step := _step_value(min_field, 59)) is not None:
        unit = "Every minute" if step == 1 else f"Every {step} min"
        if hour_field == "*":
            if parsed.dow_wild:
                return unit
            suffix = "on weekdays" if day_label == "Weekdays" else (
                "on weekends" if day_label == "Weekends" else f"on {day_label}"
            )
            return f"{unit}, {suffix}"
        sorted_hours = sorted(parsed.hours)
        if sorted_hours == list(range(sorted_hours[0], sorted_hours[-1] + 1)) and len(sorted_hours) > 1:
            span = f"{_format_hour(sorted_hours[0])}–{_format_hour(sorted_hours[-1])}"
            if parsed.dow_wild:
                return f"{unit}, {span}"
            suffix = "on weekdays" if day_label == "Weekdays" else (
                "on weekends" if day_label == "Weekends" else f"on {day_label}"
            )
            return f"{unit}, {span} {suffix}"

    # Every N hours at minute 0
    if min_field == "0" and (hstep := _step_value(hour_field, 23)) is not None:
        unit = "Every hour" if hstep == 1 else f"Every {hstep} hours"
        if parsed.dow_wild:
            return unit
        suffix = "on weekdays" if day_label == "Weekdays" else (
            "on weekends" if day_label == "Weekends" else f"on {day_label}"
        )
        return f"{unit}, {suffix}"

    return cleaned
