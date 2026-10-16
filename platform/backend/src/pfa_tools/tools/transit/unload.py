"""Unloading pressure: per warehouse, per day, do the arriving containers fit?

A container reaches the warehouse on ETA + `eta_offset_days`. Each day a
warehouse unloads up to its capacity for that weekday; what doesn't fit waits
for the next day. Containers already late count as arriving today; records
late beyond `stale_days` are left out (they're listed as suspicious instead —
mostly arrived containers the system never received). Containers already
receiving are being unloaded and don't queue; parcels (no container) don't
either.
"""

from datetime import date, timedelta
from typing import Optional

from pydantic import BaseModel, Field

from pfa_tools.tools.transit.models import Container
from pfa_tools.tools.transit.settings import Settings

OK = "ok"  # everything due is unloaded the same day
BUSY = "busy"  # some of it waits, less than a day's work
OVER = "over"  # more than a day's work is waiting


class Day(BaseModel):
    day: date
    capacity: int
    arriving: list[str] = Field(default_factory=list)  # container keys due that day
    queue: int = 0  # waiting from before + arriving
    unloaded: int = 0
    backlog: int = 0  # left for the next day
    level: str = OK


def arrival_day(c: Container, settings: Settings) -> Optional[date]:
    """When the container should reach the warehouse."""
    return c.eta + timedelta(days=settings.eta_offset_days) if c.eta else None


def is_stale(c: Container, settings: Settings, as_of: date) -> bool:
    return bool(c.eta) and (as_of - c.eta).days > settings.stale_days


def plan(containers: list[Container], settings: Settings, as_of: date) -> dict[str, list[Day]]:
    """{warehouse: [Day …]} from as_of over `horizon_days`."""
    days = [as_of + timedelta(days=i) for i in range(settings.horizon_days)]
    due: dict[str, dict[date, list[str]]] = {}
    for c in containers:
        if not c.on_water or c.parcel or not c.warehouse or is_stale(c, settings, as_of):
            continue
        arrive = arrival_day(c, settings)
        if arrive is None or arrive > days[-1]:
            continue
        due.setdefault(c.warehouse, {}).setdefault(max(arrive, as_of), []).append(c.key)

    out: dict[str, list[Day]] = {}
    for warehouse, by_day in sorted(due.items()):
        week = settings.week(warehouse)
        workdays = [v for v in week if v > 0]
        day_cap = sum(workdays) / len(workdays) if workdays else 0
        backlog = 0
        rows = []
        for d in days:
            arriving = sorted(by_day.get(d, []))
            capacity = week[d.weekday()]
            queue = backlog + len(arriving)
            unloaded = min(queue, capacity)
            backlog = queue - unloaded
            level = OK if backlog == 0 else (BUSY if backlog <= day_cap else OVER)
            rows.append(Day(day=d, capacity=capacity, arriving=arriving, queue=queue,
                            unloaded=unloaded, backlog=backlog, level=level))
        out[warehouse] = rows
    return out
