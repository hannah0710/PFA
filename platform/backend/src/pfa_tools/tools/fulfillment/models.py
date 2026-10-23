"""What one pull of a warehouse's confirmed orders looks like, normalized.

Both sources — a live pull (sources/live.py) and the 10-08 browser export
(sources/legacy.py) — produce a `Snapshot`; every rule works on that.
"""

import re
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from pfa_tools.integrations.pfa.parse import day  # noqa: F401 (re-exported)


class Line(BaseModel):
    """One item on an order (several rows for the same item are summed)."""

    item: str
    product_id: str
    name: str = ""
    quantity: float
    case_pack: float = 0
    #: Locked for this order line: everything, and the part locked on
    #: in-transit stock. On-hand locked = the difference.
    lock_total: float = 0
    lock_expected: float = 0
    #: The warehouse's unlocked on-hand stock of this product (quantityFree);
    #: the same number on every order that carries the product.
    free: float = 0

    @property
    def lock_on_hand(self) -> float:
        return self.lock_total - self.lock_expected

    @property
    def short(self) -> float:
        """Pieces not yet covered by on-hand locks."""
        return max(0.0, self.quantity - self.lock_on_hand)


class Order(BaseModel):
    id: str
    number: str  # SO#
    agent_no: str = ""  # the part after @ in "85309 - @41411"
    ship_date: Optional[date] = None
    cancel_date: Optional[date] = None
    customer_id: str = ""
    customer: str = ""
    rep: str = ""
    corp: str = ""
    external_corp: str = ""
    po_number: str = ""
    amount: float = 0
    pallets: float = 0
    #: The order header's own "all stock arrived" flag ("Arrived" / "Not
    #: Arrival"); matched "every line locked on hand" on 227 and 271 orders.
    arrival_status: str = ""
    note: str = ""
    #: The order's own status: "Confirmed" or "Wait Auditing" ("" in old pulls,
    #: which only ever held confirmed orders).
    status: str = ""
    lines: list[Line] = Field(default_factory=list)

    @property
    def quantity(self) -> float:
        return sum(l.quantity for l in self.lines)

    @property
    def wait_audit(self) -> bool:
        return self.status.strip().lower().replace(" ", "") == "waitauditing"


class ContainerLock(BaseModel):
    """Part of an order line locked on one in-transit shipment."""

    order_number: str
    item: str
    product_id: str = ""
    quantity: float
    eta: Optional[date] = None
    container: str = ""  # e.g. CSGU6408156
    loading_order: str = ""  # 装柜单号, e.g. 2026United-155
    shipment: str = ""  # 运输单号, e.g. CQ20260908037005
    status: str = ""  # In Transit / Receiveing / Arrived
    transport_type: str = ""


class Incoming(BaseModel):
    """A product on an in-transit shipment (StockExpectedPaged)."""

    product_id: str
    item: str = ""
    eta: Optional[date] = None
    quantity: float = 0
    quantity_locked: float = 0
    container: str = ""
    loading_order: str = ""
    shipment: str = ""
    overdue: bool = False  # came from expectedType=-1 (date passed)

    @property
    def unlocked(self) -> float:
        return max(0.0, self.quantity - self.quantity_locked)


class TransitLine(BaseModel):
    """One SKU on an overseas container (TransportOrderSubSelect)."""

    product_id: str = ""
    item: str = ""
    name: str = ""
    pieces: float = 0
    locked: float = 0  # pieces customer orders have locked on it
    customer_order: str = ""  # the customer order it was bought for, if any

    @property
    def unlocked(self) -> float:
        return max(0.0, self.pieces - self.locked)


class TransitContainer(BaseModel):
    """An overseas container headed for the warehouse, not received yet."""

    id: str = ""
    shipment: str = ""  # 运输单号, CQ…
    container: str = ""
    loading_order: str = ""  # 装柜单号
    eta: Optional[date] = None
    status: str = ""
    lines: list[TransitLine] = Field(default_factory=list)


class Snapshot(BaseModel):
    pulled_at: datetime
    warehouse: str
    warehouse_id: str = ""
    source: str = "live"  # live | replay
    #: The day the pull describes ("today" for overdue / window checks).
    as_of: date
    #: The ship-date horizon the pull covered (orders beyond it weren't read).
    horizon_days: int = 30
    orders: list[Order] = Field(default_factory=list)
    #: Every confirmed order number holding stock at the warehouse, in or out
    #: of the window — to notice orders that vanish between pulls.
    confirmed_numbers: list[str] = Field(default_factory=list)
    #: Every Wait Auditing order number at the warehouse (empty in pulls from
    #: before 2026-10-22) — a waiting order that's still there isn't "gone".
    wait_audit_numbers: list[str] = Field(default_factory=list)
    container_locks: list[ContainerLock] = Field(default_factory=list)
    incoming: list[Incoming] = Field(default_factory=list)
    #: Every overseas container headed here and not received yet, whether or
    #: not an order is locked on it (empty in pulls from before 2026-10-19).
    transit: list[TransitContainer] = Field(default_factory=list)
    #: Confirmed orders shipping after the horizon with every piece already
    #: locked on hand (empty in pulls from before 2026-10-22).
    later_locked: list[Order] = Field(default_factory=list)
    requests: int = 0
    #: Parts of the pull that failed without failing it (shown on the pages).
    warnings: list[str] = Field(default_factory=list)


# --- parsing helpers shared by the sources ----------------------------------------


def split_order_no(number: str, external: str = "") -> tuple[str, str]:
    """('85309', '41411') from '85309 - @41411', or from number + '@41411'."""
    number = str(number or "").strip()
    if "@" in number:
        head, tail = number.split("@", 1)
        return head.strip(" -"), tail.strip()
    return number, str(external or "").strip().lstrip("@").strip()


def norm_name(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()
