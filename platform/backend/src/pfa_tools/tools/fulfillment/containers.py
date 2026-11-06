"""Which C orders a container pickup would complete.

A C order's short line is locked on one or more in-transit shipments
(OrderExpectedSubPaged). The line is covered when every container it's locked
on has arrived and the locked quantity covers what it still lacks. When all
its short lines are covered the order can ship whole once those containers
are picked up.

A short line locked on nothing (a Wait Auditing order, or a confirmed one
nobody locked on a shipment) can still be covered by an arrived container
that carries the product unlocked: by item. Lines are served confirmed
orders first, then Wait Auditing ones, each by ship date; a container's
unlocked pieces are used once (earliest arrival first), and a line is only
served when the arrived containers can cover all of it. Such a line needs
locking before it ships; its container counts as one the order depends on.

Containers are matched on the loading order (2026MT-171, United-109) first —
some MT containers have no container number in the system — and the
container number second. They come from three places: the shipments short
lines are locked on, the in-transit stock of short products, and every
overseas container headed for the warehouse and not received yet.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from pfa_tools.tools.fulfillment.arrived import ArrivedList, loading_key
from pfa_tools.tools.fulfillment.classify import C, Classified, hand_out_order
from pfa_tools.tools.fulfillment.models import ContainerLock, Incoming, Order, TransitContainer

READY = "ready"  # ① every container it needs has arrived
PARTIAL = "partial"  # ② some lines covered, still waiting on other containers
WAITING = "waiting"  # ③ none of its containers have arrived

LINE_COVERED = "covered"
LINE_NOT_ARRIVED = "not_arrived"
LINE_SHORT_LOCKED = "short_locked"  # all arrived, but locked less than it lacks
LINE_NO_LOCK = "no_lock"  # not locked on any shipment
LINE_BY_ITEM = "by_item"  # not locked, but an arrived container has it unlocked

#: Line states that count as covered once their containers are picked up.
COVERED = {LINE_COVERED, LINE_BY_ITEM}


@dataclass
class Container:
    key: str  # loading_key, else the container number
    container: str = ""
    loading_order: str = ""
    eta: Optional[date] = None
    status: str = ""
    arrived: bool = False
    arrived_on: Optional[date] = None  # from the pasted list
    listed: bool = False  # on the pasted list

    def label(self) -> str:
        if self.container and self.loading_order:
            return f"{self.container}（{self.loading_order}）"
        return self.container or self.loading_order


def container_key(container: str, loading_order: str) -> str:
    return loading_key(loading_order) or (container or "").upper()


@dataclass
class LineMatch:
    order: str
    item: str
    product_id: str
    remaining: float
    locked: float  # on shipments, for this line
    state: str
    containers: list[str] = field(default_factory=list)  # keys this line is locked on
    arrived: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # locked on an abnormal old record
    #: By item: container key → pieces taken from its unlocked stock.
    by_item: dict[str, float] = field(default_factory=dict)


@dataclass
class Matched:
    containers: dict[str, Container] = field(default_factory=dict)
    lines: list[LineMatch] = field(default_factory=list)
    status: dict[str, str] = field(default_factory=dict)  # C order → READY/PARTIAL/WAITING
    needs: dict[str, set] = field(default_factory=dict)  # C order → container keys it waits on
    mode: str = "eta"  # eta | list
    unmatched_entries: list = field(default_factory=list)  # pasted lines matching no known container
    #: (order, container key) pairs that depend on the container by item.
    by_item: set = field(default_factory=set)

    def lines_of(self, order: str) -> list[LineMatch]:
        return [l for l in self.lines if l.order == order]


def build_containers(
    locks: list[ContainerLock],
    incoming: list[Incoming],
    arrived: ArrivedList,
    as_of: date,
    stale_before: Optional[date] = None,
    grace_days: int = 0,
    transit: list[TransitContainer] = (),
) -> tuple[dict[str, Container], list]:
    """Every container the pull mentions, and whether it counts as arrived.
    Without a pasted list: ETA passed or within `grace_days` from today (the
    system's ETA tends to trail the real arrival) — but not so long ago that
    it's an abnormal record (an ETA a year back that never got received)."""
    found: dict[str, Container] = {}

    def add(container: str, loading: str, eta: Optional[date], status: str = "") -> None:
        key = container_key(container, loading)
        if not key:
            return
        c = found.setdefault(key, Container(key=key))
        c.container = c.container or (container or "").upper()
        c.loading_order = c.loading_order or loading or ""
        if eta and (c.eta is None or eta < c.eta):
            c.eta = eta
        c.status = c.status or status

    for lock in locks:
        add(lock.container, lock.loading_order, lock.eta, lock.status)
    for row in incoming:
        add(row.container, row.loading_order, row.eta)
    for t in transit:
        add(t.container, t.loading_order, t.eta, t.status)

    unmatched = []
    if arrived:
        for c in found.values():
            entry = arrived.find(c.container, c.loading_order)
            c.listed = entry is not None
            c.arrived = c.listed
            c.arrived_on = entry.on if entry else None
        for e in arrived.entries:
            if not any(
                (e.container and e.container == c.container) or (e.loading and e.loading == loading_key(c.loading_order))
                for c in found.values()
            ):
                unmatched.append(e)
                key = e.loading or e.container
                found[key] = Container(
                    key=key, container=e.container, loading_order=e.loading,
                    arrived=True, arrived_on=e.on, listed=True,
                )
    else:
        for c in found.values():
            c.arrived = (
                c.eta is not None
                and c.eta <= as_of + timedelta(days=grace_days)
                and not (stale_before and c.eta < stale_before)
            )
    return found, unmatched


def match(
    orders: list[Order],
    classified: Classified,
    locks: list[ContainerLock],
    incoming: list[Incoming],
    arrived: ArrivedList,
    as_of: date,
    stale_before: Optional[date] = None,
    grace_days: int = 0,
    transit: list[TransitContainer] = (),
) -> Matched:
    containers, unmatched = build_containers(locks, incoming, arrived, as_of, stale_before, grace_days, transit)
    out = Matched(containers=containers, mode="list" if arrived else "eta", unmatched_entries=unmatched)

    by_line: dict[tuple[str, str], list[ContainerLock]] = {}
    for lock in locks:
        by_line.setdefault((lock.order_number, lock.item), []).append(lock)

    # 1. by lock: the shipments each short line is locked on.
    c_orders = [o for o in orders if classified.tier.get(o.number) == C]
    for order in c_orders:
        for state in classified.short_lines(order.number):
            held = by_line.get((order.number, state.item), [])
            keys = []
            for lock in held:
                key = container_key(lock.container, lock.loading_order)
                if key and key not in keys:
                    keys.append(key)
            arrived_keys = [k for k in keys if containers[k].arrived]
            locked = sum(l.quantity for l in held)
            # A record with neither container nor loading order has no key;
            # it still shows in the stale-lock list (by shipment number).
            stale = list(dict.fromkeys(
                k for l in held
                if stale_before and l.eta and l.eta < stale_before
                and (k := container_key(l.container, l.loading_order))
            ))
            if not held:
                verdict = LINE_NO_LOCK
            elif len(arrived_keys) < len(keys):
                verdict = LINE_NOT_ARRIVED
            elif locked < state.remaining:
                verdict = LINE_SHORT_LOCKED
            else:
                verdict = LINE_COVERED
            out.lines.append(LineMatch(
                order=order.number, item=state.item, product_id=state.product_id,
                remaining=state.remaining, locked=locked, state=verdict,
                containers=keys, arrived=arrived_keys, stale=stale,
            ))

    # 2. by item: lines locked on nothing, from arrived containers' unlocked stock.
    supply = _unlocked_supply(containers, incoming, transit)
    rank = {o.number: i for i, o in enumerate(sorted(c_orders, key=hand_out_order))}
    loose = sorted(
        (l for l in out.lines if l.state == LINE_NO_LOCK and l.remaining > 0),
        key=lambda l: (rank.get(l.order, 0), l.item),
    )
    for line in loose:
        offers = [
            (k, have) for k, have in supply.get(line.product_id, {}).items()
            if have > 0 and containers[k].arrived
        ] or [
            (k, have) for k, have in supply.get(f"#{line.item.upper()}", {}).items()
            if have > 0 and containers[k].arrived
        ]
        if sum(have for _, have in offers) < line.remaining:
            continue  # the arrived containers can't cover it: leave it short
        offers.sort(key=lambda kv: (containers[kv[0]].arrived_on or containers[kv[0]].eta or date.max, kv[0]))
        need = line.remaining
        pool = supply.get(line.product_id) if line.product_id in supply else supply[f"#{line.item.upper()}"]
        for key, have in offers:
            if need <= 0:
                break
            take = min(have, need)
            pool[key] -= take
            need -= take
            line.by_item[key] = take
        line.state = LINE_BY_ITEM
        line.containers = list(line.by_item)
        line.arrived = list(line.by_item)
        out.by_item.update((line.order, k) for k in line.by_item)

    # 3. per order: what it waits on, and whether it's complete.
    for order in c_orders:
        mine = out.lines_of(order.number)
        out.needs[order.number] = {k for l in mine for k in l.containers}
        if mine and all(l.state in COVERED for l in mine):
            out.status[order.number] = READY
        elif any(l.state in COVERED or l.arrived for l in mine):
            out.status[order.number] = PARTIAL
        else:
            out.status[order.number] = WAITING
    return out


def _unlocked_supply(
    containers: dict[str, Container], incoming: list[Incoming], transit: list[TransitContainer]
) -> dict[str, dict[str, float]]:
    """{product id (or "#ITEM"): {container key: unlocked pieces}}.

    The container's own lines (transport order) when the pull has them,
    else the product's in-transit stock rows (one per shipment, repeated
    per container — the largest is kept)."""
    out: dict[str, dict[str, float]] = {}
    from_transit: set = set()
    for t in transit:
        key = container_key(t.container, t.loading_order)
        if key not in containers:
            continue
        for l in t.lines:
            for ident in filter(None, (l.product_id, f"#{l.item.upper()}" if l.item else "")):
                out.setdefault(ident, {})
                out[ident][key] = out[ident].get(key, 0.0) + l.unlocked
                from_transit.add((ident, key))
    for row in incoming:
        key = container_key(row.container, row.loading_order)
        if key not in containers or (row.product_id, key) in from_transit:
            continue
        cur = out.setdefault(row.product_id, {})
        cur[key] = max(cur.get(key, 0.0), row.unlocked)
    return out


@dataclass
class Alternative:
    container: str  # label
    key: str
    unlocked: float
    eta: Optional[date]


def alternatives(line: LineMatch, matched: Matched, incoming: list[Incoming]) -> list[Alternative]:
    """Other arrived containers carrying this product with enough unlocked —
    candidates to move the lock to (check the unlocked quantity in the system
    first)."""
    seen: dict[str, Alternative] = {}
    for row in incoming:
        if row.product_id != line.product_id:
            continue
        key = container_key(row.container, row.loading_order)
        c = matched.containers.get(key)
        if not c or not c.arrived or key in line.containers:
            continue
        # Rows are per shipment; the same container repeats — keep the largest.
        if row.unlocked >= line.remaining and (key not in seen or row.unlocked > seen[key].unlocked):
            seen[key] = Alternative(container=c.label(), key=key, unlocked=row.unlocked, eta=c.eta)
    return sorted(seen.values(), key=lambda a: -a.unlocked)
