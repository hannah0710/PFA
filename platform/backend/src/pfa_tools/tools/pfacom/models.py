"""One pull of PFA.com's sales orders, normalized.

Times are kept as the portal sends them (with their offset, +08:00); the
compute step converts them to the business time zone in settings. Fields
that are only a date (ship date, pay-by date) are read as that date.
"""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class Event(BaseModel):
    """One entry of the order's change log ("Trace")."""

    at: datetime
    operator: str = ""
    description: str = ""


class Payment(BaseModel):
    """One collection (or refund) recorded against the order."""

    at: Optional[datetime] = None
    refund: bool = False
    method: str = ""  # Stripe, Check, Wire Transfer …
    amount: float = 0
    status: str = ""  # Success, Wait Payment, Pending Verification …

    @property
    def ok(self) -> bool:
        return self.status.lower() == "success"


class Shipment(BaseModel):
    """The warehouse's outbound order (wms.pfa.com SO…) for this order. Its
    times are the latest over its lines, None until every line has one."""

    number: str
    warehouse: str = ""
    status: int = 0
    status_name: str = ""  # Wait Allocate / Allocated / Picked / Shipped …
    released_at: Optional[datetime] = None  # created in the WMS
    allocated_at: Optional[datetime] = None
    picked_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None


class Order(BaseModel):
    id: str
    number: str
    customer_id: str = ""
    customer: str = ""
    customer_code: str = ""
    contact: str = ""  # the bill-to contact
    state: str = ""  # bill-to state code (IL)
    city: str = ""
    user_name: str = ""  # the account the order was placed under
    rep: str = ""
    is_pfa_order: bool = False  # placed at pfa.com checkout
    is_platform: bool = False  # "From PFA"
    quote_number: str = ""  # CQ… — made from a sales quotation
    trade_type: str = ""
    status: int = 0
    status_name: str = ""
    term: str = ""  # Prepaid / NET30 …
    transport: str = ""  # Own Truck / Package Express …
    warehouse: str = ""
    external_corp: str = ""  # the company that fulfils it (MY SALES LLC …)
    external_number: str = ""  # its order there (@94008)
    amount: float = 0
    gross_profit: float = 0
    freight: float = 0  # charged to the customer
    pieces: float = 0
    paid_amount: float = 0
    invoice_status: str = ""  # Paid Up / Unpaid / Reviewing
    created_at: datetime
    ship_date: Optional[date] = None  # expectedDate: when it should ship
    pay_by: Optional[date] = None  # requirePayDate
    completed_at: Optional[datetime] = None  # deliveryTime
    events: list[Event] = Field(default_factory=list)
    payments: list[Payment] = Field(default_factory=list)
    #: Not cancelled ones, oldest first; empty if it never reached the WMS.
    shipments: list[Shipment] = Field(default_factory=list)

    def first(self, prefix: str) -> Optional[Event]:
        hits = [e for e in self.events if e.description.startswith(prefix)]
        return min(hits, key=lambda e: e.at) if hits else None

    @property
    def creator(self) -> str:
        e = self.first("Create the order")
        return e.operator if e else ""


class Snapshot(BaseModel):
    pulled_at: datetime
    as_of: date
    orders: list[Order] = Field(default_factory=list)
    #: The company the login was under (switched back to it after the pull).
    login_corp: str = ""
    #: False when the payment records couldn't be read: paid / unpaid then
    #: comes from the order's invoice status, without a time.
    payments_read: bool = True
    #: False when the WMS outbound orders couldn't be read: ship time then
    #: comes from the portal's completion time, with no stages.
    wms_read: bool = True
    requests: int = 0
    warnings: list[str] = Field(default_factory=list)
