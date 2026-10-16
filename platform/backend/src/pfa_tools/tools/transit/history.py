"""Which warehouse each transport order was headed for, pull by pull.

The portal's log says *that* the target warehouse changed, not from what to
what; the pulls before and after a change tell. Kept as one small file so a
pull doesn't have to read every saved snapshot:

    ~/.pfa-tools/transit/warehouse_history.json
        {transport order id: {"shipment": "CQ…",
                              "points": [[pulled_at, warehouse, run id], …]}}

A point is added when the warehouse differs from the last one, and the last
point is moved forward to each pull that still sees the container — so the
last point says when it was last seen, and in which run. Built from the
saved runs the first time it's needed.
"""

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

from pydantic import BaseModel, Field

from pfa_tools.core.config import tool_dir
from pfa_tools.tools.transit import runs
from pfa_tools.tools.transit.models import Container, Snapshot


class Point(BaseModel):
    at: datetime
    warehouse: str
    run_id: str


class Track(BaseModel):
    shipment: str = ""
    points: list[Point] = Field(default_factory=list)

    def before(self, at: datetime) -> Optional[Point]:
        earlier = [p for p in self.points if p.at < at]
        return earlier[-1] if earlier else None


History = dict[str, Track]


def _path() -> Path:
    return tool_dir("transit") / "warehouse_history.json"


def _add(history: History, at: datetime, run_id: str, containers: Iterable[Container]) -> None:
    for c in containers:
        track = history.setdefault(c.id, Track(shipment=c.shipment))
        track.shipment = c.shipment or track.shipment
        last = track.points[-1] if track.points else None
        if last and last.at >= at:
            continue  # already recorded from this or a later pull
        point = Point(at=at, warehouse=c.warehouse, run_id=run_id)
        if last and last.warehouse == c.warehouse and len(track.points) > 1 and track.points[-2].warehouse == c.warehouse:
            track.points[-1] = point  # same as the two before: just "still seen"
        else:
            track.points.append(point)


def load() -> History:
    path = _path()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return {cid: Track.model_validate(t) for cid, t in data.items()}
    history: History = {}
    for r in sorted(runs.list_runs(), key=lambda r: r["pulled_at"] or ""):
        snap = runs.load(r["id"])
        _add(history, snap.pulled_at, r["id"], [*snap.containers, *snap.others])
    save(history)
    return history


def save(history: History) -> None:
    data = {cid: t.model_dump(mode="json") for cid, t in history.items()}
    _path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def record(history: History, snapshot: Snapshot, run_id: str) -> History:
    _add(history, snapshot.pulled_at, run_id, [*snapshot.containers, *snapshot.others])
    save(history)
    return history


@lru_cache(maxsize=8)
def _run(run_id: str) -> Optional[Snapshot]:
    try:
        return runs.load(run_id)
    except FileNotFoundError:
        return None


def snapshot_before(history: History, container_id: str, at: datetime) -> Optional[Snapshot]:
    """The last pull before `at` that saw the container."""
    track = history.get(container_id)
    point = track.before(at) if track else None
    return _run(point.run_id) if point else None


def seen_before(history: History, container_id: str, at: datetime) -> Optional[Container]:
    """The container as the last pull before `at` saw it (its lines, locks,
    orders then)."""
    snap = snapshot_before(history, container_id, at)
    if snap is None:
        return None
    return next((c for c in [*snap.containers, *snap.others] if c.id == container_id), None)
