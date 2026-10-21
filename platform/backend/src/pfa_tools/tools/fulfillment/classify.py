"""A / B / C: can an order ship from on-hand stock?

Orders never ship partially, so an order is judged as a whole.

* A — every line's on-hand lock (lock − expected lock) covers its quantity.
* B — not, but the warehouse's unlocked on-hand stock (quantityFree) covers
  the rest once it's handed out in ship-date order. Needs locking first.
* C — still short after that: waits on a container.

The hand-out is line by line: orders by ship date, the same day the bigger
order (pieces) first, each short line taking what's left of its product. A
C order's lines therefore take free stock too, and what they still lack is
the shortfall a container has to cover — exactly how the 10-08 run counted
(A 75 / B 20 / C 176, and every C line's 仍缺).

Wait Auditing orders come after every confirmed one: free stock goes to the
confirmed orders first, what's left to the ones still waiting for approval.

The order header's arrivalStatus ("Arrived") matched A on 227 and 271 orders;
a disagreement is reported, not trusted either way.
"""

from dataclasses import dataclass, field

from pfa_tools.tools.fulfillment.models import Order

A, B, C = "A", "B", "C"


@dataclass
class LineState:
    order: str
    item: str
    product_id: str
    quantity: float
    lock_on_hand: float
    short: float  # before free stock
    from_free: float  # free stock handed to this line
    remaining: float  # still short: what a container has to bring


@dataclass
class Classified:
    tier: dict[str, str] = field(default_factory=dict)  # order number → A/B/C
    lines: dict[tuple[str, str], LineState] = field(default_factory=dict)  # (order, item)
    #: Orders whose header arrivalStatus disagrees with the line check.
    status_mismatch: list[tuple[str, str, str]] = field(default_factory=list)  # (order, header, tier)

    def short_lines(self, order: str) -> list[LineState]:
        return [s for (o, _), s in self.lines.items() if o == order and s.remaining > 0]


def hand_out_order(order: Order) -> tuple:
    """Confirmed orders before Wait Auditing ones; then the earliest ship
    date first; the same day, the bigger order first."""
    return (1 if order.wait_audit else 0, order.ship_date, -order.quantity, order.number)


def classify(orders: list[Order]) -> Classified:
    out = Classified()
    free: dict[str, float] = {}
    for order in orders:
        for line in order.lines:
            free.setdefault(line.product_id, line.free)

    for order in sorted(orders, key=hand_out_order):
        all_on_hand = True
        all_covered = True
        for line in order.lines:
            short = line.short
            take = min(free.get(line.product_id, 0.0), short) if short > 0 else 0.0
            if take:
                free[line.product_id] -= take
            remaining = short - take
            out.lines[(order.number, line.item)] = LineState(
                order=order.number, item=line.item, product_id=line.product_id,
                quantity=line.quantity, lock_on_hand=line.lock_on_hand,
                short=short, from_free=take, remaining=remaining,
            )
            all_on_hand &= short <= 0
            all_covered &= remaining <= 0
        tier = A if all_on_hand else B if all_covered else C
        out.tier[order.number] = tier
        header = (order.arrival_status or "").strip()
        if header and (header.lower() == "arrived") != (tier == A):
            out.status_mismatch.append((order.number, header, tier))
    return out
