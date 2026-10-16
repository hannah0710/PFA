"""Containers sent to another warehouse while on their way.

The portal's log says when the target warehouse changed and who changed it,
not from what to what. The pulls tell: the warehouse at the last pull before
the change is where it was going, the one at the first pull after is where it
goes now. A change before the first pull that saw the container has no known
"from"; one with another change between it and a pull has the unknown side
left blank too.

Only warehouse-to-warehouse counts: a change whose "from" is known to be no
warehouse at all is a first assignment, and one that ends where it started
changed nothing. One Move per container: its latest change, the earlier ones
in the window listed with it.
"""

from datetime import datetime, timedelta
from typing import Optional

from pfa_tools.tools.transit.history import History, seen_before, snapshot_before
from pfa_tools.tools.transit.models import Container, Move, MoveLine, MoveOrder, OrderLock, Snapshot, Step
from pfa_tools.tools.transit.settings import Settings

def _ends(points: list[tuple[datetime, str]], at: datetime, changes: list[datetime]):
    """(from, to) around a change at `at`; None where not known."""
    before = [p for p in points if p[0] < at]
    after = [p for p in points if p[0] > at]
    others = [t for t in changes if t != at]
    frm = to = None
    if before and not any(before[-1][0] < t < at for t in others):
        frm = before[-1][1]
    if after and not any(at < t < after[0][0] for t in others):
        to = after[0][1]
    return frm, to


def _sides(warehouse: str, frm: str, to: str) -> str:
    if frm and warehouse == frm:
        return "from"
    if to and warehouse == to:
        return "to"
    return "other"


def build_moves(snapshot: Snapshot, history: History, settings: Settings) -> list[Move]:
    """Moves within `move_days`; `history` is as it was before this pull."""
    since = snapshot.pulled_at - timedelta(days=settings.move_days)
    locked_on = _locks(snapshot)
    now = {(l.order_number, l.item, l.warehouse): l for l in snapshot.order_locks}
    out: list[Move] = []
    for c in [*snapshot.containers, *snapshot.others]:
        times = [ch.at for ch in c.changes]
        track = history.get(c.id)
        points = [(p.at, p.warehouse) for p in track.points] if track else []
        points = sorted({t: (t, w) for t, w in [*points, (snapshot.pulled_at, c.warehouse)]}.values())
        steps = []
        for ch in c.changes:
            if ch.at < since:
                continue
            frm, to = _ends(points, ch.at, times)
            if frm == "" or (frm is not None and frm == to):
                continue  # a first assignment, or no net change
            steps.append(Step(at=ch.at, operator=ch.operator, from_warehouse=frm or "", to_warehouse=to or ""))
        if not steps:
            continue
        *earlier, last = sorted(steps, key=lambda x: x.at)
        ch = next(x for x in c.changes if x.at == last.at)
        move = Move(
            container_id=c.id, key=c.key, container=c.container, shipment=c.shipment,
            loading_order=c.loading_order, at=last.at, operator=last.operator, description=ch.description,
            from_warehouse=last.from_warehouse, to_warehouse=last.to_warehouse, warehouse_now=c.warehouse,
            status_name=c.status_name, eta=c.eta, arrived=c.arrived, earlier=earlier[::-1],
        )
        old = seen_before(history, c.id, last.at)
        old_snap = snapshot_before(history, c.id, last.at)
        move.lines = _lines(c, old)
        move.orders = _orders(c, old, move.from_warehouse, move.to_warehouse or c.warehouse,
                              locked_on, _locks(old_snap) if old_snap else {}, now)
        out.append(move)
    out.sort(key=lambda m: m.at, reverse=True)
    return out


def _lines(c: Container, old: Optional[Container]) -> list[MoveLine]:
    was = {}
    if old:
        for l in old.lines:
            was[l.product_id or l.item] = was.get(l.product_id or l.item, 0) + l.locked
    return [
        MoveLine(item=l.item, name=l.name, pieces=l.pieces, locked=l.locked,
                 locked_before=was.get(l.product_id or l.item) if old else None)
        for l in sorted(c.lines, key=lambda l: (-(l.locked or 0), -l.pieces))
    ]


Locks = dict[tuple[str, str], dict[str, tuple[Container, float]]]


def _locks(snapshot: Snapshot) -> Locks:
    """(order, SKU) → {container id: (container, pieces locked on it)}."""
    out: Locks = {}
    for c in [*snapshot.containers, *snapshot.others]:
        for o in c.orders:
            per = out.setdefault((o.order_number, o.item), {})
            per[c.id] = (c, per.get(c.id, (c, 0))[1] + o.quantity)
    return out


def _orders(c: Container, old: Optional[Container], frm: str, to: str,
            locked_on: Locks, locked_before: Locks,
            now_locks: dict[tuple[str, str, str], OrderLock]) -> list[MoveOrder]:
    out: list[MoveOrder] = []
    now = {(o.order_number, o.item) for o in c.orders}
    for o in c.orders:
        out.append(MoveOrder(**o.model_dump(), side=_sides(o.warehouse, frm, to), still_locked=True))
    for o in old.orders if old else []:
        if (o.order_number, o.item) not in now:
            # Locks are per warehouse: one on the container then was an order
            # of the warehouse it was headed for then (older pulls didn't
            # record the order's warehouse).
            wh = o.warehouse or old.warehouse
            # where its lock went: containers holding more of it than before
            # the change (one already holding some of it shows only the gain)
            key = (o.order_number, o.item)
            was = locked_before.get(key, {})
            gains = [
                (x, qty - was.get(cid, (x, 0))[1])
                for cid, (x, qty) in locked_on.get(key, {}).items()
                if cid != c.id and qty > was.get(cid, (x, 0))[1]
            ]
            out.append(MoveOrder(
                **{**o.model_dump(), "warehouse": wh}, side=_sides(wh, frm, to), still_locked=False,
                relocked_to="、".join(" · ".join(v for v in (x.loading_order, x.container) if v) for x, _ in gains),
                relocked_eta=max((x.eta for x, _ in gains if x.eta), default=None),
                relocked_quantity=sum(q for _, q in gains),
                now=now_locks.get((o.order_number, o.item, wh)),
            ))
    rank = {"from": 0, "other": 1, "to": 2}
    out.sort(key=lambda o: (rank[o.side], o.ship_date or datetime.max.date(), o.order_number))
    return out
