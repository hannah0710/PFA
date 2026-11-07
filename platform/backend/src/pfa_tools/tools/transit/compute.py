"""A saved pull → everything the pages show: summary, containers, calendar,
exceptions. Pure: same snapshot + settings, same result."""

from datetime import date, timedelta
from typing import Optional

from pfa_tools.core.i18n import is_en, saved, tr
from pfa_tools.tools.transit import exceptions, unload
from pfa_tools.tools.transit.models import Container, Snapshot
from pfa_tools.tools.transit.scope import in_scope
from pfa_tools.tools.transit.settings import WEEKDAYS, WEEKDAYS_EN, Settings
from pfa_tools.tools.transit.sources import live as live_source

UNASSIGNED = ("未指定仓", "No warehouse")
SOON_DAYS = 7
PRESSURE_DAYS = 14


def _container_row(c: Container, settings: Settings, as_of: date, issues: list[exceptions.Issue]) -> dict:
    arrive = unload.arrival_day(c, settings)
    return {
        "id": c.id, "key": c.key, "container": c.container, "shipment": c.shipment,
        "loading_order": c.loading_order, "note": c.note,
        "warehouse": c.warehouse or tr(*UNASSIGNED), "destination": c.destination, "origin": c.origin,
        "status": c.status, "status_name": c.status_name, "on_water": c.on_water, "receiving": c.receiving,
        "parcel": c.parcel,
        "departure": c.departure, "eta": c.eta, "arrive": arrive, "arrived": c.arrived,
        "days_left": (arrive - as_of).days if arrive else None,
        "stale": unload.is_stale(c, settings, as_of),
        "cases": c.cases, "pieces": c.pieces, "pieces_received": c.pieces_received, "volume": c.volume,
        "locked": c.locked, "sku_count": c.sku_count,
        "issues": sorted({i.group for i in issues}),
        "orders": [o.model_dump() for o in c.orders],
        "lines": [
            {"item": l.item, "name": l.name, "cases": l.cases, "pieces": l.pieces,
             "received": l.pieces_received, "locked": l.locked, "case_pack": l.case_pack,
             "related_order": l.customer_order}
            for l in sorted(c.lines, key=lambda l: -l.pieces)
        ],
    }


def compute(snapshot: Snapshot, settings: Settings, as_of: Optional[date] = None) -> dict:
    as_of = as_of or snapshot.as_of
    containers = in_scope(snapshot.containers, settings.warehouse_list())
    wanted = {w.lower() for w in settings.warehouse_list()}
    since = snapshot.pulled_at - timedelta(days=settings.move_days)
    moves = [
        m for m in snapshot.moves
        if m.at >= since and (not wanted or {m.from_warehouse.lower(), m.to_warehouse.lower(), m.warehouse_now.lower()} & wanted)
    ]
    issues = exceptions.find(containers, settings, as_of, moves)
    by_container: dict[str, list[exceptions.Issue]] = {}
    for i in issues:
        by_container.setdefault(i.container_id, []).append(i)
    rows = [_container_row(c, settings, as_of, by_container.get(c.id, [])) for c in containers]
    rows.sort(key=lambda r: (r["arrive"] or date.max, r["key"]))

    plan = unload.plan(containers, settings, as_of)
    pressure_end = as_of + timedelta(days=PRESSURE_DAYS)
    pressure = sorted({
        d.day for days in plan.values() for d in days if d.level != unload.OK and d.day < pressure_end
    })

    live = [r for r in rows if not r["stale"] and not r["parcel"]]
    soon_end = as_of + timedelta(days=SOON_DAYS)
    warehouses = sorted({r["warehouse"] for r in rows}, key=lambda w: (w == tr(*UNASSIGNED), w))
    summary = {
        "on_water": sum(1 for r in live if r["on_water"]),
        "receiving": sum(1 for r in live if r["receiving"]),
        "arriving_soon": sum(1 for r in live if r["on_water"] and r["arrive"] and r["arrive"] < soon_end),
        "pieces_on_water": sum(r["pieces"] for r in live if r["on_water"]),
        "stale": sum(1 for r in rows if r["stale"]),
        "parcels": sum(1 for r in rows if r["parcel"] and not r["stale"]),
        "issues": {g: sum(1 for i in issues if i.group == g) for g in exceptions.GROUPS},
        "pressure_days": len(pressure),
        "moves": len(moves),
        "first_pressure_day": pressure[0] if pressure else None,
        "by_warehouse": [
            {"warehouse": w,
             "on_water": sum(1 for r in live if r["warehouse"] == w and r["on_water"]),
             "receiving": sum(1 for r in live if r["warehouse"] == w and r["receiving"]),
             "arriving_soon": sum(1 for r in live if r["warehouse"] == w and r["on_water"]
                                  and r["arrive"] and r["arrive"] < soon_end)}
            for w in warehouses
        ],
    }
    return {
        "run": {"pulled_at": snapshot.pulled_at, "as_of": as_of, "requests": snapshot.requests,
                "warnings": [saved(w, live_source.WARNINGS) for w in snapshot.warnings], "total": len(snapshot.containers)},
        "summary": summary,
        "warehouses": warehouses,
        "weekdays": WEEKDAYS_EN if is_en() else WEEKDAYS,
        "containers": rows,
        "calendar": [
            {"warehouse": w, "week": settings.week(w), "days": [d.model_dump() for d in days]}
            for w, days in plan.items()
        ],
        "issues": [i.model_dump() for i in issues],
        "moves": [m.model_dump() for m in moves],
        "groups": exceptions.group_labels(),
    }
