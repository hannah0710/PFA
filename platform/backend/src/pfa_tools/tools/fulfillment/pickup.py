"""In what order to pick up the arrived containers.

Two orders, chosen in settings:

* by ship date — the C orders a pickup completes, earliest ship date first,
  each adding the containers it still needs. When the same day's orders need
  several, the one more of that day's orders depend on goes first, then the
  one more C orders overall depend on, then the one that arrived earlier.
* by big-customer cancel date — the container whose big-customer order
  (Burlington, Five Below …) is cancelled soonest goes first; then the
  earliest ship date on it, then the most orders depending on it.

After the containers ready orders need come the other arrived ones: those
only orders still waiting on another container depend on, then those no C
order depends on (greyed out — pick up last).
"""

from dataclasses import dataclass, field
from datetime import date
from itertools import groupby
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.fulfillment.containers import READY, Matched
from pfa_tools.tools.fulfillment.models import Order
from pfa_tools.tools.fulfillment.scope import is_big_customer
from pfa_tools.tools.fulfillment.settings import SORT_BIG_CUSTOMER, Settings

KIND_PICK = "pick"
KIND_WAITING_OTHERS = "waiting_others"
KIND_IDLE = "idle"

_FAR = date.max


@dataclass
class CustomerCount:
    name: str
    orders: int
    earliest_ship: Optional[date]


@dataclass
class PickupRow:
    seq: Optional[int]
    kind: str
    key: str
    container: str
    loading_order: str
    eta: Optional[date]
    eta_passed: bool
    arrived_on: Optional[date]
    orders: list[str] = field(default_factory=list)  # ready C orders depending on it, by ship date
    overdue: int = 0
    customers: list[CustomerCount] = field(default_factory=list)
    earliest_ship: Optional[date] = None
    earliest_big_cancel: Optional[date] = None
    new_ready: list[str] = field(default_factory=list)
    cumulative: int = 0
    past_cancel: list[str] = field(default_factory=list)
    waiting_orders: list[str] = field(default_factory=list)  # C orders still short elsewhere


def order_line(order: Order, as_of: date) -> str:
    """'Ship 10/07 / Cancel 10/13 18024 @41811 PO#7787168006 Burlington Merchandising Corp'."""
    ship = order.ship_date.strftime("%m/%d") if order.ship_date else "—"
    cancel = order.cancel_date.strftime("%m/%d") if order.cancel_date else "—"
    if order.cancel_date and order.cancel_date < as_of:
        cancel += tr(" ⚠已过", " ⚠passed")
    agent = f" @{order.agent_no}" if order.agent_no else ""
    po = f" PO#{order.po_number}" if order.po_number else ""
    pending = tr(" 【待审核】", " [Wait Auditing]") if order.wait_audit else ""
    return f"Ship {ship} / Cancel {cancel} {order.number}{agent}{po} {order.customer}{pending}"


def plan(orders: list[Order], matched: Matched, settings: Settings, as_of: date) -> list[PickupRow]:
    by_no = {o.number: o for o in orders}
    ready = sorted(
        (by_no[n] for n, s in matched.status.items() if s == READY and n in by_no),
        key=lambda o: (o.ship_date or _FAR, o.number),
    )
    depends: dict[str, list[str]] = {}
    for order in ready:
        for key in matched.needs.get(order.number, ()):
            depends.setdefault(key, []).append(order.number)

    def arrived_day(key: str) -> date:
        c = matched.containers[key]
        return c.arrived_on or c.eta or _FAR

    def big_cancel(key: str) -> Optional[date]:
        dates = [
            by_no[n].cancel_date for n in depends.get(key, ())
            if by_no[n].cancel_date and is_big_customer(by_no[n].customer, settings)
        ]
        return min(dates) if dates else None

    def earliest_ship(key: str) -> Optional[date]:
        dates = [by_no[n].ship_date for n in depends.get(key, ()) if by_no[n].ship_date]
        return min(dates) if dates else None

    sequence: list[str] = []
    if settings.pickup_sort == SORT_BIG_CUSTOMER:
        sequence = sorted(
            depends,
            key=lambda k: (big_cancel(k) or _FAR, earliest_ship(k) or _FAR, -len(depends[k]), arrived_day(k), k),
        )
    else:
        for _, same_day in groupby(ready, key=lambda o: o.ship_date):
            same_day = list(same_day)
            new = {k for o in same_day for k in matched.needs.get(o.number, ()) if k not in sequence}
            day_count = {k: sum(1 for o in same_day if k in matched.needs.get(o.number, ())) for k in new}
            sequence += sorted(new, key=lambda k: (-day_count[k], -len(depends[k]), arrived_day(k), k))

    rows: list[PickupRow] = []
    picked: set = set()
    counted: set = set()
    for i, key in enumerate(sequence, start=1):
        picked.add(key)
        complete = [o.number for o in ready if o.number not in counted and matched.needs[o.number] <= picked]
        counted.update(complete)
        rows.append(_row(i, KIND_PICK, key, depends[key], complete, len(counted), by_no, matched, as_of, big_cancel(key)))

    waiting: dict[str, list[str]] = {}
    for number, status in matched.status.items():
        if status != READY:
            for key in matched.needs.get(number, ()):
                waiting.setdefault(key, []).append(number)
    rest = [k for k, c in matched.containers.items() if c.arrived and k not in picked]
    rest.sort(key=lambda k: (0 if waiting.get(k) else 1, arrived_day(k), k))
    for key in rest:
        row = _row(None, KIND_WAITING_OTHERS if waiting.get(key) else KIND_IDLE, key, [], [], len(counted), by_no, matched, as_of, None)
        row.waiting_orders = sorted(waiting.get(key, []))
        rows.append(row)
    return rows


def _row(seq, kind, key, numbers, complete, cumulative, by_no, matched: Matched, as_of, big_cancel) -> PickupRow:
    c = matched.containers[key]
    deps = sorted((by_no[n] for n in numbers), key=lambda o: (o.ship_date or _FAR, o.number))
    customers: dict[str, CustomerCount] = {}
    for o in deps:
        cc = customers.setdefault(o.customer, CustomerCount(o.customer, 0, o.ship_date))
        cc.orders += 1
        if o.ship_date and (cc.earliest_ship is None or o.ship_date < cc.earliest_ship):
            cc.earliest_ship = o.ship_date
    return PickupRow(
        seq=seq, kind=kind, key=key, container=c.container, loading_order=c.loading_order,
        eta=c.eta, eta_passed=bool(c.eta and c.eta < as_of), arrived_on=c.arrived_on,
        orders=[o.number for o in deps],
        overdue=sum(1 for o in deps if o.ship_date and o.ship_date < as_of),
        customers=sorted(customers.values(), key=lambda x: (x.earliest_ship or _FAR, x.name)),
        earliest_ship=deps[0].ship_date if deps else None,
        earliest_big_cancel=big_cancel,
        new_ready=complete, cumulative=cumulative,
        past_cancel=[o.number for o in deps if o.cancel_date and o.cancel_date < as_of],
    )
