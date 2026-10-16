"""What one pull of the overseas containers looks like, normalized.

One `Container` per transport order (运输单, CQ…): the portal ships one
container per overseas transport order. Its lines are the SKUs on board.
"""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.parse import container_no, loading_key


class OrderHit(BaseModel):
    """A customer order line waiting on this container."""

    order_number: str
    customer: str = ""
    warehouse: str = ""  # the order's warehouse
    status: str = ""  # Confirmed / Preparing / Abnormal
    corp: str = ""  # the company the order belongs to (United Scents LLC, MY SALES LLC …)
    product_id: str = ""
    external_corp: str = ""  # the order's external company, when it has one
    item: str = ""
    quantity: float = 0
    ship_date: Optional[date] = None
    cancel_date: Optional[date] = None


class OrderLock(BaseModel):
    """One order's lock on one SKU at one warehouse (an OrderLockPaged row)."""

    order_number: str
    item: str
    warehouse: str = ""
    status: str = ""
    ordered: float = 0
    locked: float = 0  # all of it: on hand + in transit
    locked_transit: float = 0

    @property
    def on_hand(self) -> float:
        return self.locked - self.locked_transit


class Change(BaseModel):
    """A "target warehouse changed" entry in the transport order's log."""

    at: datetime
    operator: str = ""
    description: str = ""


class Line(BaseModel):
    product_id: str = ""
    item: str = ""
    name: str = ""
    cases: float = 0
    pieces: float = 0
    pieces_received: float = 0
    case_pack: float = 0
    #: Pieces of it customer orders have locked (in transit).
    locked: float = 0
    #: Exclusive lines: bought for this customer order.
    customer_order: str = ""
    customer: str = ""


class Container(BaseModel):
    id: str
    shipment: str = ""  # 运输单号, CQ20260919037004
    container: str = ""  # 柜号, CSGU6408156
    loading_order: str = ""  # 装柜单号, 2026MT-208
    note: str = ""  # 备注 (bak): forwarder / carrier, TRANSLINK-CMA 顺远
    type: int = ep.TRANSPORT_TYPE_OVERSEAS
    status: int = ep.TRANSPORT_IN_TRANSIT
    status_name: str = ""
    warehouse: str = ""
    warehouse_id: str = ""
    corp: str = ""
    corp_id: str = ""
    destination: str = ""
    origin: str = ""
    departure: Optional[date] = None
    eta: Optional[date] = None
    #: Set when receiving starts (status Receiving / Arrived).
    arrived: Optional[date] = None
    cases: float = 0
    pieces: float = 0
    cases_received: float = 0
    pieces_received: float = 0
    volume: float = 0
    #: The portal's own 收货异常 flag.
    receive_abnormal: bool = False
    lines: list[Line] = Field(default_factory=list)
    orders: list[OrderHit] = Field(default_factory=list)
    #: Its target-warehouse changes, from the portal's log (oldest first).
    changes: list[Change] = Field(default_factory=list)

    @property
    def key(self) -> str:
        """Container number, else the loading order, else the shipment."""
        return (
            container_no(self.container) or self.container.strip().upper()
            or loading_key(self.loading_order) or self.loading_order.strip()
            or self.shipment or self.id
        )

    @property
    def locked(self) -> float:
        return sum(l.locked for l in self.lines)

    @property
    def sku_count(self) -> int:
        return len({l.item or l.product_id for l in self.lines})

    @property
    def on_water(self) -> bool:
        return self.status in (ep.TRANSPORT_LOADING, ep.TRANSPORT_IN_TRANSIT)

    @property
    def parcel(self) -> bool:
        """Air freight / express parcels (UPS, FedEx, 空派) ride as overseas
        transport orders too, but never get a container number once under
        way. They don't queue for unloading. Still loading without a number
        is a container whose number isn't known yet."""
        return not self.container and self.status in (ep.TRANSPORT_IN_TRANSIT, ep.TRANSPORT_RECEIVING)

    @property
    def receiving(self) -> bool:
        return self.status == ep.TRANSPORT_RECEIVING


class MoveOrder(OrderHit):
    side: str = "other"  # from (the old warehouse's order) / to / other
    #: Still locked on this container at this pull; False = it was before
    #: the change (an earlier pull saw it) and isn't any more.
    still_locked: bool = True
    #: When not: the container the lock is on now, if this pull saw it
    #: ("2026United-154 · CSNU5708501"), and that container's ETA.
    relocked_to: str = ""
    relocked_eta: Optional[date] = None
    relocked_quantity: float = 0  # pieces more on those containers than before the change
    #: The order's lock on this SKU at its warehouse at this pull (None = it
    #: holds none there any more, or wasn't looked up).
    now: Optional[OrderLock] = None


class MoveLine(BaseModel):
    item: str = ""
    name: str = ""
    pieces: float = 0
    locked: float = 0
    locked_before: Optional[float] = None  # at the last pull before the change


class Step(BaseModel):
    """An earlier change of the same container, within the window."""

    at: datetime
    operator: str = ""
    from_warehouse: str = ""
    to_warehouse: str = ""


class Move(BaseModel):
    """A container sent to another warehouse while on its way: its latest
    change in the window, the earlier ones in `earlier`."""

    container_id: str
    key: str
    container: str = ""
    shipment: str = ""
    loading_order: str = ""
    at: datetime
    operator: str = ""
    description: str = ""
    #: '' = not known: the change came before the first pull that saw it.
    from_warehouse: str = ""
    to_warehouse: str = ""
    warehouse_now: str = ""
    status_name: str = ""
    eta: Optional[date] = None
    arrived: Optional[date] = None
    lines: list[MoveLine] = Field(default_factory=list)
    orders: list[MoveOrder] = Field(default_factory=list)
    earlier: list[Step] = Field(default_factory=list)  # newest first


class Snapshot(BaseModel):
    pulled_at: datetime
    as_of: date
    source: str = "live"
    containers: list[Container] = Field(default_factory=list)
    #: Moved containers no longer in the on-the-way list (arrived since, say),
    #: looked up for the moves; not counted anywhere else.
    others: list[Container] = Field(default_factory=list)
    moves: list[Move] = Field(default_factory=list)
    #: Every order × SKU lock row read this pull (the orders behind the moves).
    order_locks: list[OrderLock] = Field(default_factory=list)
    requests: int = 0
    #: Parts of the pull that failed without failing it (shown on the pages).
    warnings: list[str] = Field(default_factory=list)
