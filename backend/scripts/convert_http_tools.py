"""Turns the dashboard's http tools into code tools with the same names and ids.

    python -m scripts.convert_http_tools          # says what would change
    python -m scripts.convert_http_tools --apply  # changes it
    python -m scripts.convert_http_tools --undo   # puts the http tools back

Converted tools wait for the user's approval, and so do their automations, which keep
their last values until then. Run it from backend/.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.db import tools
from app.db.database import Database
from app.models import Tool, ToolCreate
from app.services import approvals
from app.services import tools as service

CALTRAIN = """async def run(inputs, ctx):
    r = await ctx.fetch(
        "https://api.511.org/transit/StopMonitoring",
        query={
            "api_key": ctx.secrets["sf_bay_511_api_key"],
            "agency": "CT",
            "stopCode": inputs["station_code"],
            "format": "json",
        },
    )
    if not r.ok:
        raise ValueError(f"511 answered {r.status}: {r.text[:300]}")
    return r.json()["ServiceDelivery"]["StopMonitoringDelivery"]["MonitoredStopVisit"]
"""

FINNHUB = """async def run(inputs, ctx):
    r = await ctx.fetch(
        "https://finnhub.io/api/v1/quote",
        query={"symbol": inputs["symbol"], "token": ctx.secrets["finnhub_api_token"]},
    )
    if not r.ok:
        raise ValueError(f"Finnhub answered {r.status}: {r.text[:300]}")
    return r.json()
"""

_CALENDAR = """    r = await ctx.fetch(
        "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        headers={"Authorization": f"Bearer {ctx.secrets['access_token']}"},
        query={
%s
            "singleEvents": "true",
            "orderBy": "startTime",
        },
    )
    if not r.ok:
        raise ValueError(f"Google Calendar answered {r.status}: {r.text[:300]}")
    return r.json()["items"]
"""

NEXT_EVENTS = (
    """from datetime import datetime

async def run(inputs, ctx):
    offset = datetime.now().astimezone().isoformat()[-6:]
    start = f"{inputs['date']}T{inputs['hour']:02d}:{inputs['minute']:02d}:00{offset}"
"""
    + _CALENDAR % '            "timeMin": start,\n            "maxResults": "3",'
)

EVENTS_FROM_NOW = (
    "async def run(inputs, ctx):\n"
    + _CALENDAR
    % (
        '            "timeMin": inputs["timeMin"],\n'
        '            "timeMax": inputs["timeMax"],\n'
        '            "maxResults": "2500",'
    )
)

CONFIGS: dict[str, dict[str, Any]] = {
    "caltrain_next_departures": {
        "source": CALTRAIN, "hosts": ["api.511.org"], "secret_places": ["query"]
    },
    "finnhub_stock_quote": {
        "source": FINNHUB, "hosts": ["finnhub.io"], "secret_places": ["query"]
    },
    "google_calendar_next_events": {"source": NEXT_EVENTS, "hosts": ["www.googleapis.com"]},
    "google_calendar_events_from_now": {"source": EVENTS_FROM_NOW, "hosts": ["www.googleapis.com"]},
}


def converted(tool: Tool) -> ToolCreate:
    fields = tool.model_dump(include=set(ToolCreate.model_fields))
    return ToolCreate.model_validate(fields | {"kind": "code", "config": CONFIGS[tool.name]})


async def convert(db: Database, backup: Path, *, apply: bool) -> list[str]:
    """Nothing changes unless every tool can be converted."""
    old = [t for t in await tools.list_all(db) if t.kind == "http"]
    if unknown := [t.name for t in old if t.name not in CONFIGS]:
        raise SystemExit(f"no code version of: {', '.join(unknown)}")
    new = {t.id: converted(t) for t in old}
    for data in new.values():
        await service.check(db, data)
    if apply and old:
        if backup.exists():
            raise SystemExit(f"{backup} already exists; move it first")
        backup.write_text(json.dumps([t.model_dump(mode="json") for t in old], indent=2))
        for tool_id, data in new.items():
            await service.update(db, tool_id, data)
        await approvals.waiting(db)
    return [t.name for t in old]


async def undo(db: Database, backup: Path) -> list[str]:
    old = [Tool.model_validate(t) for t in json.loads(backup.read_text())]
    for tool in old:
        fields = tool.model_dump(include=set(ToolCreate.model_fields))
        await service.update(db, tool.id, ToolCreate.model_validate(fields))
    await approvals.waiting(db)
    backup.rename(backup.with_suffix(".undone.json"))
    return [t.name for t in old]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    backup = settings.data_dir / "http_tools_backup.json"
    db = await Database.open(settings.db_path)
    try:
        if args.undo:
            print("Put back:", ", ".join(await undo(db, backup)))
            return
        names = await convert(db, backup, apply=args.apply)
        print("Converted:" if args.apply else "Would convert:", ", ".join(names) or "nothing")
        if args.apply:
            print("Waiting for approval:", ", ".join(a.name for a in await approvals.waiting(db)))
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
