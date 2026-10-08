"""Normalized shapes.

Field names here are the business vocabulary from the report's own column
headers, not the API's spelling — rules written from the playbook read these,
so they should say what the warehouse team says. `raw` keeps whatever the
mapping didn't claim, so nothing is lost.
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


class WarehouseStock(BaseModel):
    """One warehouse's slice of a product's stock.

    Lock quantities come in pairs: an approved figure and a pending-approval
    figure (the portal's "contain wait audit" numbers, shown in parentheses in
    the grid and absent from the Excel export). Both are kept separate so a
    rule has to say which one it means.
    """

    warehouse_id: str
    warehouse_name: str

    retail_saleable: float = 0
    retail_wait_receive: float = 0
    transfer_wait_receive: float = 0

    wholesale_locked_local: float = 0
    wholesale_locked_local_pending: float = 0
    wholesale_locked_transfer: float = 0
    wholesale_locked_transfer_pending: float = 0
    wholesale_locked_expected: float = 0
    wholesale_locked_expected_pending: float = 0

    wholesale_saleable: float = 0
    wholesale_expected: float = 0

    # Not shown on this report's columns but present per warehouse; kept
    # because a restock rule may care that stock is mid-outbound or flagged.
    outbounding: float = 0
    abnormal: float = 0
    online_order_lock: float = 0

    is_soldout: bool = False

    #: How far below zero the API's `quantityWholesaleExpected` was, when it
    #: was negative — more locked against expected stock (e-commerce and
    #: wholesale customers together) than is actually inbound. Washed to 0 in
    #: `wholesale_expected`; kept here so the run can flag it for a person.
    wholesale_expected_overlocked: float = 0
    #: Unlocked expected stock on shipments that aren't lockable (status
    #: Receiving, or long overdue) — taken out of `wholesale_expected` before
    #: the rules run, kept here for the hint. See lock_cover.is_unreliable.
    wholesale_expected_unreliable: float = 0

    @property
    def locked_local_incl_pending(self) -> float:
        return self.wholesale_locked_local + self.wholesale_locked_local_pending

    @property
    def locked_transfer_incl_pending(self) -> float:
        return self.wholesale_locked_transfer + self.wholesale_locked_transfer_pending

    @property
    def locked_expected_incl_pending(self) -> float:
        return self.wholesale_locked_expected + self.wholesale_locked_expected_pending

    @property
    def locked_total(self) -> float:
        """Every lock on this warehouse, approved only."""
        return (
            self.wholesale_locked_local
            + self.wholesale_locked_transfer
            + self.wholesale_locked_expected
        )

    @property
    def locked_total_incl_pending(self) -> float:
        return (
            self.locked_local_incl_pending
            + self.locked_transfer_incl_pending
            + self.locked_expected_incl_pending
        )


class Velocity(BaseModel):
    """How fast a product is selling *now*, and which rate demand rests on.

    Computed once per run by `velocity.apply` — whether the latest day was
    recorded, and the store-wide rhythm factors, depend on every product.
    """

    #: "normal" | "delisted" | "slowing" | "surging" — see velocity.py.
    status: str = "normal"
    #: Which rate `demand_daily` is: "avg7" | "recent" | "last_day" | "none".
    basis: str = "avg7"
    demand_daily: float = 0.0
    #: The latest day and the recent daily rate, raw and store-normalized.
    last_day: float = 0.0
    recent: float = 0.0
    last_day_norm: float = 0.0
    recent_norm: float = 0.0


class ProductRow(BaseModel):
    """One product, with its per-warehouse stock and sales velocity."""

    product_id: str
    sku: str
    name: str = ""
    name_cn: str = ""
    category: str = ""
    image_path: str = ""

    case_pack: float = 0
    pallet_rate: float = 0
    layer_rate: float = 0
    case_weight: float = 0
    case_volume: float = 0
    upc: str = ""
    #: The product master row behind this retail product — joins to
    #: biz.pfa.com/product/manage, where `origin`/`brand` come from.
    wholesale_product_id: str = ""
    #: The wholesale (ERP) product number, e.g. "24051-12" for retail 24051-B —
    #: what people write when they ask for stock. From the product master.
    wholesale_number: str = ""
    #: From the product master (see `products.attach`); "" until attached.
    origin: str = ""
    brand: str = ""
    #: Unit price per piece from the product master; 0 until attached.
    unit_price: float = 0

    qty_wait_confirm: float = 0

    sales_today: float = 0
    sales_past_1d: float = 0
    sales_past_2d: float = 0
    sales_past_7d: float = 0
    sales_past_30d: float = 0
    avg_daily_7d: float = 0
    avg_daily_30d: float = 0

    stockout_date_7d: str = ""
    stockout_date_30d: str = ""

    warehouses: dict[str, WarehouseStock] = Field(default_factory=dict)
    soldout_warehouses: set[str] = Field(default_factory=set)

    #: Set by `velocity.apply`; None means "not assessed", and demand falls
    #: back to the 7-day average.
    velocity: Optional[Velocity] = None

    #: True when this SKU appears on more than one row of the same pull. The
    #: report can carry a SKU twice with different case specs, so neither row
    #: is silently dropped and a rule can decide what to do.
    duplicate_sku: bool = False

    raw: dict[str, Any] = Field(default_factory=dict, repr=False)

    def _sum(self, attr: str) -> float:
        return sum(getattr(w, attr) for w in self.warehouses.values())

    @property
    def total_retail_saleable(self) -> float:
        return self._sum("retail_saleable")

    @property
    def total_wholesale_saleable(self) -> float:
        return self._sum("wholesale_saleable")

    @property
    def total_wholesale_expected(self) -> float:
        return self._sum("wholesale_expected")

    @property
    def total_locked(self) -> float:
        return self._sum("locked_total")

    @property
    def total_locked_incl_pending(self) -> float:
        return self._sum("locked_total_incl_pending")

    @property
    def total_incoming(self) -> float:
        """Stock on its way in: retail receipts plus inbound transfers."""
        return self._sum("retail_wait_receive") + self._sum("transfer_wait_receive")

    @property
    def demand_daily(self) -> float:
        """The daily rate every rule sizes demand against.

        The 7-day average unless `velocity.apply` found the product delisted,
        slowing or surging — see velocity.py.
        """
        if self.velocity is None:
            return self.avg_daily_7d
        return self.velocity.demand_daily

    @property
    def days_cover_7d(self) -> Optional[float]:
        """Days of retail cover at the 7-day sales rate.

        None when nothing sold — the API answers that case with sentinels
        (16,817 days, a stockout date in 2035) that must never reach a
        decision as if they were real.
        """
        if not self.avg_daily_7d:
            return None
        return self.total_retail_saleable / self.avg_daily_7d

    @property
    def days_cover_30d(self) -> Optional[float]:
        if not self.avg_daily_30d:
            return None
        return self.total_retail_saleable / self.avg_daily_30d

    def warehouse(self, name: str) -> Optional[WarehouseStock]:
        return self.warehouses.get(name)


class Decision(BaseModel):
    """One recommended action for one product."""

    sku: str
    product_id: str
    action: str
    quantity: Optional[float] = None
    #: Whole cases, when the rule rounds to case pack. None when it doesn't, or
    #: when the product has no usable case pack.
    quantity_cases: Optional[int] = None
    from_warehouse: Optional[str] = None
    to_warehouse: Optional[str] = None
    #: Which pool the quantity comes from, when a rule draws on more than one
    #: (e.g. stock on hand vs an incoming shipment).
    source_pool: Optional[str] = None
    reason: str = ""
    rule_id: str = ""

    #: 1-based rank of this product by last-7-day sales among the products
    #: this run covered (best seller = 1). Set by `rules.engine.run` from the
    #: same ranking `top_n`/`rank_by_sales` produced — a rule never computes
    #: this itself. None only when a decision came from somewhere that skipped
    #: the engine (e.g. a test building a `Decision` directly).
    sales_rank: Optional[int] = None

    #: Urgency tier the rule assigned itself (P0/P1/P2), for rules whose
    #: urgency isn't the R1/R2 cover-days picture — release, cross-region.
    #: None means "look it up from the region's `RegionPriority`".
    priority: Optional[str] = None

    #: True when the recommendation rests on something a person should check
    #: before acting — `reason` says what.
    needs_review: bool = False

    #: True when this locks an incoming shipment that lands *after* current
    #: cover runs out — the lock is still raised, but e-commerce will be out of
    #: stock in between, so the live-stream listing needs adjusting.
    listing_risk: bool = False
    #: Delivery date (YYYY-MM-DD) of the earliest late shipment behind a
    #: `listing_risk` lock. None otherwise.
    arrival_date: Optional[str] = None

    #: Who asked for this: "系统" (the rules), "外部" (an external ad-hoc
    #: request only), or "外部修改" (it overrode a system decision) — see boss.py.
    source: str = "系统"
    #: When the boss overrode the system: what the system had proposed (pcs).
    system_quantity: Optional[float] = None
    #: Boss-merge notes for a person, e.g. "与系统建议相反".
    note: str = ""

    #: The numbers behind `reason`, in machine-readable form, so the report can
    #: put them in their own columns. Keys are rule-specific and optional —
    #: a lock or transfer rule need not fill the same ones a cover rule does.
    details: dict[str, float] = Field(default_factory=dict)
