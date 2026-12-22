"""Playbook rule 2 — e-commerce lock cover.

Rule 1 moves stock that is already locked into the retail pool. This rule asks
the prior question: is enough stock locked for e-commerce at all? The target is a
**2-month supply**, measured against average daily sales of the last 7 days, with
demand split NJ 70% / CA 30%.

Coverage is everything already committed to e-commerce — retail stock on hand and
inbound, plus every lock bucket, approved and pending. Note this counts pending
locks, where rule 1 refuses to *move* them: an unapproved lock can't be actioned,
but the stock behind it is still spoken for.

Where a new lock is placed turns on one question: **will what's already committed
last until the expected stock lands?** Pools are drawn in this order:

1. Expected stock arriving inside the current cover — it carries the lock and the
   saleable stock stays with the wholesale team.
2. Stock in the building.
3. Expected stock arriving *after* the current cover runs out. Still worth
   locking, but e-commerce will be out of stock until it lands, so the decision
   is marked `listing_risk` — the live-stream listing needs adjusting so it
   doesn't keep selling through the gap.

Only the *unlocked* part of a shipment is lockable: a shipment's
`quantityExpected` is its full size, and what's already locked against it is
reported separately in `quantityLock`. Per warehouse, the total is also capped at
the report's own `wholesale_expected` (unlocked expected) figure.

**Bridging.** Expected locks count toward the 2 months, but can't be sold or
moved until they land. A region can read 90 days covered with nothing in the
building (60113-A at CA, 2026-12-22: 0 retail, 0 locked on hand, 1,824 locked
expected, 888 saleable) — no lock was raised here, and rule 1 had nothing locked
to move. So where a region leans on expected locks, what it can use *now*
(coverage without the expected locks) must also last the retail cover days
(NJ 14 / CA 10). The shortfall is locked from saleable stock first; the rest of
the 2-month gap, if any, follows in the usual order.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Mapping, Optional, Sequence

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.cases import round_down_to_cases, round_up_to_cases
from pfa_tools.tools.restock.units import region_daily_7d

ACTION = "LOCK_STOCK"

#: "2 months" of supply.
COVER_DAYS = 60

POOL_ON_HAND = "on-hand"
POOL_EXPECTED = "expected"
#: Expected stock that lands after the current cover runs out — see module
#: docstring.
POOL_EXPECTED_LATE = "expected-late"

#: Draw order. Expected stock in time first, so saleable stock stays with the
#: wholesale team; late expected last, since locking it leaves a stockout gap.
POOL_ORDER = (POOL_EXPECTED, POOL_ON_HAND, POOL_EXPECTED_LATE)

#: Nothing at the source rounds up to even one whole case, so there is
#: nothing to lock — whether that's because nothing is unlocked there at all,
#: or what's unlocked is less than one case. There is no minimum-size floor
#: below that any more (an earlier version dropped anything under 10 cases;
#: see rules/retail_cover.py's module docstring for why it was removed —
#: same reasoning applies here).
BLOCKED_NOTHING_LOCKABLE = "nothing lockable"

#: Shown on a row whose shipment has no usable delivery date, so a person checks
#: the transport order before acting rather than trusting an assumed schedule.
ETA_UNKNOWN = "ETA unknown — verify the transport order"

#: Everything already committed to e-commerce.
COVERAGE_FIELDS = (
    "retail_saleable",
    "retail_wait_receive",
    "transfer_wait_receive",
    "wholesale_locked_local",
    "wholesale_locked_local_pending",
    "wholesale_locked_transfer",
    "wholesale_locked_transfer_pending",
    "wholesale_locked_expected",
    "wholesale_locked_expected_pending",
)
#: The part of it that hasn't landed.
EXPECTED_LOCK_FIELDS = ("wholesale_locked_expected", "wholesale_locked_expected_pending")

#: Days a region's usable stock must last while its expected locks are on the
#: way — the retail cover targets of rule 1.
BRIDGE_DAYS: Mapping[str, float] = {"NJ": 14, "CA": 10}


@dataclass(frozen=True)
class LockRegion:
    """A demand region: whose stock counts, and where new locks go first."""

    name: str
    demand_share: float
    #: Coverage is pooled across these; locks are placed in this order.
    warehouses: tuple[str, ...]


DEFAULT_REGIONS: tuple[LockRegion, ...] = (
    LockRegion("NJ", 0.70, ("NJ(Heller)", "NJ(Ethel)")),
    LockRegion("CA", 0.30, ("CA",)),
)


@dataclass(frozen=True)
class Arrival:
    """One incoming shipment against a product at a warehouse."""

    quantity: float
    days_until_delivery: Optional[float]
    delivery_date: str = ""
    transport_order: str = ""
    status: str = ""
    quantity_locked: float = 0.0
    #: The portal's transport-order status code (20 In Transit, 25 Receiving).
    status_code: Optional[int] = None
    #: Days past the delivery date (0 when not yet due or undated).
    days_overdue: float = 0.0
    #: Set by `mark_unreliable`: this shipment isn't lockable — it's being
    #: received, or long overdue — so no rule counts it as expected stock.
    unreliable: bool = False

    @property
    def unlocked(self) -> float:
        """What's left to lock: `quantity` is the whole shipment, and part of it
        may already be locked."""
        return max(self.quantity - self.quantity_locked, 0.0)

    @property
    def eta_known(self) -> bool:
        return self.days_until_delivery is not None

    def arrives_within(self, days: float) -> bool:
        """An unknown ETA is not assumed to arrive in time — it's flagged instead."""
        return self.eta_known and self.days_until_delivery <= days


@dataclass(frozen=True)
class LockAllocation:
    """One lock to raise: cases against one pool at one warehouse."""

    warehouse: str
    pool: str
    cases: int
    quantity: float
    available: float
    eta_unknown: bool = False
    #: Late-expected pool only: the earliest late shipment's delivery date and
    #: how many days e-commerce is out of stock before it lands.
    arrival_date: str = ""
    arrival_days: Optional[float] = None
    stockout_gap_days: Optional[float] = None

    @property
    def listing_risk(self) -> bool:
        return self.pool == POOL_EXPECTED_LATE


@dataclass
class LockAssessment:
    """One region's coverage gap and what can be locked against it."""

    region: str
    gap: float
    need_cases: int
    cover_days: float
    allocations: list[LockAllocation] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    blocked_reason: Optional[str] = None
    #: Set when saleable stock is locked to bridge the wait for expected locks:
    #: days the region's usable stock (coverage without them) lasts.
    bridge_cover_days: Optional[float] = None
    #: True when the 2-month target itself is met and only the bridge is short;
    #: `gap` / `cover_days` then describe the bridge.
    bridge_only: bool = False

    @property
    def locking_cases(self) -> int:
        return sum(a.cases for a in self.allocations)

    @property
    def viable(self) -> bool:
        return bool(self.decisions)


class LockCoverRule:
    """Flags products holding less than a 2-month lock for e-commerce."""

    rule_id = "R2-lock-cover"
    priority = 20

    def __init__(
        self,
        regions: Sequence[LockRegion] = DEFAULT_REGIONS,
        cover_days: int = COVER_DAYS,
        min_region_daily: float = 0.0,
        bridge_days: Mapping[str, float] = BRIDGE_DAYS,
    ):
        total_share = sum(r.demand_share for r in regions)
        if regions and abs(total_share - 1.0) > 0.001:
            raise ValueError(
                "demand shares must sum to 1.0, got "
                f"{total_share:.3f} across {[r.name for r in regions]}"
            )
        self.regions = tuple(regions)
        self.cover_days = cover_days
        #: A region selling less than this a day (its share of the last 7
        #: days) gets no new lock.
        self.min_region_daily = min_region_daily
        #: Region name → days its usable stock must last (see module docstring).
        self.bridge_days = dict(bridge_days)

    def evaluate(
        self, product: ProductRow, context: RuleContext
    ) -> Optional[list[Decision]]:
        decisions = [
            decision
            for assessment in self.assess(product, context)
            for decision in assessment.decisions
        ]
        return decisions or None

    def assess(
        self, product: ProductRow, context: RuleContext
    ) -> list[LockAssessment]:
        if not product.demand_daily:
            return []

        return [
            assessment
            for region in self.regions
            if any(w in context.warehouses for w in region.warehouses)
            for assessment in [self._assess_region(product, region, context)]
            if assessment is not None
        ]

    def _assess_region(
        self, product: ProductRow, region: LockRegion, context: RuleContext
    ) -> Optional[LockAssessment]:
        if region_daily_7d(product, region.demand_share) < self.min_region_daily:
            return None
        warehouses = [w for w in region.warehouses if w in context.warehouses]
        daily_demand = region.demand_share * product.demand_daily
        coverage = _coverage(product, warehouses)
        required = self.cover_days * daily_demand
        gap = required - coverage
        usable = coverage - _coverage(product, warehouses, EXPECTED_LOCK_FIELDS)
        bridge = self._bridge(product, region, warehouses, daily_demand, coverage, usable)
        if gap <= 0:
            if not bridge:
                return None
            return self._bridge_assessment(product, region, daily_demand, coverage, usable, bridge)

        cover_days = coverage / daily_demand
        need_cases, _ = round_up_to_cases(gap, product.case_pack)
        assessment = LockAssessment(
            region=region.name,
            gap=gap,
            need_cases=need_cases or 0,
            cover_days=cover_days,
            allocations=self._allocate(
                product, warehouses, need_cases, cover_days, context, bridge
            ),
            bridge_cover_days=usable / daily_demand if bridge else None,
        )

        if assessment.locking_cases == 0:
            assessment.blocked_reason = BLOCKED_NOTHING_LOCKABLE
            return assessment

        locking = sum(a.quantity for a in assessment.allocations)
        shared = {
            "cover_days": round(cover_days, 2),
            "required_days": float(self.cover_days),
            "daily_demand": round(daily_demand, 2),
            "available": round(coverage, 2),
            "required": round(required, 2),
            "shortfall": round(gap, 2),
            "need_cases": assessment.need_cases,
            "unfilled": round(max(gap - locking, 0.0), 2),
        }
        assessment.decisions = [
            Decision(
                sku=product.sku,
                product_id=product.product_id,
                action=ACTION,
                quantity=allocation.quantity,
                quantity_cases=allocation.cases,
                from_warehouse=allocation.warehouse,
                to_warehouse=region.name,
                rule_id=self.rule_id,
                source_pool=allocation.pool,
                needs_review=allocation.eta_unknown,
                listing_risk=allocation.listing_risk,
                arrival_date=allocation.arrival_date or None,
                reason=_reason(region, product, allocation, assessment, self.cover_days),
                details={
                    **shared,
                    "source_available": allocation.available,
                    **_late_details(allocation),
                },
            )
            for allocation in assessment.allocations
        ]
        return assessment

    def _bridge(
        self,
        product: ProductRow,
        region: LockRegion,
        warehouses: Sequence[str],
        daily_demand: float,
        coverage: float,
        usable: float,
    ) -> list[LockAllocation]:
        """Saleable stock to lock while expected locks are on the way.

        Nothing when the region holds no expected locks: then coverage *is*
        what it can use, and the 2-month target already handles it."""
        if coverage <= usable:
            return []
        short = self.bridge_days.get(region.name, 0.0) * daily_demand - usable
        if short <= 0:
            return []
        remaining, _ = round_up_to_cases(short, product.case_pack)
        out: list[LockAllocation] = []
        for warehouse in warehouses:
            available = product.warehouses[warehouse].wholesale_saleable
            cases, _ = round_down_to_cases(available, product.case_pack)
            take = min(cases or 0, remaining or 0)
            if take > 0:
                out.append(
                    LockAllocation(
                        warehouse=warehouse,
                        pool=POOL_ON_HAND,
                        cases=take,
                        quantity=float(take * product.case_pack),
                        available=available,
                    )
                )
                remaining -= take
        return out

    def _bridge_assessment(
        self,
        product: ProductRow,
        region: LockRegion,
        daily_demand: float,
        coverage: float,
        usable: float,
        allocations: list[LockAllocation],
    ) -> LockAssessment:
        """The 2-month target is met, but only on paper: lock the bridge."""
        days = self.bridge_days[region.name]
        required = days * daily_demand
        gap = required - usable
        cover_days = usable / daily_demand
        need_cases, _ = round_up_to_cases(gap, product.case_pack)
        locking = sum(a.quantity for a in allocations)
        decisions = [
            Decision(
                sku=product.sku,
                product_id=product.product_id,
                action=ACTION,
                quantity=a.quantity,
                quantity_cases=a.cases,
                from_warehouse=a.warehouse,
                to_warehouse=region.name,
                rule_id=self.rule_id,
                source_pool=a.pool,
                reason=_bridge_reason(region, a, cover_days, days, daily_demand, coverage - usable, gap),
                details={
                    "cover_days": round(cover_days, 2),
                    "required_days": float(days),
                    "daily_demand": round(daily_demand, 2),
                    "available": round(usable, 2),
                    "required": round(required, 2),
                    "shortfall": round(gap, 2),
                    "need_cases": need_cases or 0,
                    "unfilled": round(max(gap - locking, 0.0), 2),
                    "source_available": a.available,
                },
            )
            for a in allocations
        ]
        return LockAssessment(
            region=region.name,
            gap=gap,
            need_cases=need_cases or 0,
            cover_days=cover_days,
            allocations=allocations,
            decisions=decisions,
            bridge_cover_days=cover_days,
            bridge_only=True,
        )

    def _allocate(
        self,
        product: ProductRow,
        warehouses: Sequence[str],
        need_cases: Optional[int],
        cover_days: float,
        context: RuleContext,
        bridge: Sequence[LockAllocation] = (),
    ) -> list[LockAllocation]:
        if not need_cases:
            return []

        expected = {
            w: _expected_pools(product, w, cover_days, context) for w in warehouses
        }

        # The bridge comes first; it counts toward the 2-month need.
        bridged = {a.warehouse: a.cases for a in bridge}
        allocations: list[LockAllocation] = []
        remaining = max(need_cases - sum(bridged.values()), 0)
        for pool in POOL_ORDER:
            for warehouse in warehouses:
                pools = expected[warehouse]
                extra: dict = {}
                if pool == POOL_EXPECTED:
                    available, eta_unknown = pools.in_time, pools.in_time_eta_unknown
                elif pool == POOL_EXPECTED_LATE:
                    available, eta_unknown = pools.late, False
                    if pools.first_late is not None:
                        days = pools.first_late.days_until_delivery
                        extra = {
                            "arrival_date": pools.first_late.delivery_date,
                            "arrival_days": days,
                            "stockout_gap_days": max(days - cover_days, 0.0),
                        }
                else:
                    available = product.warehouses[warehouse].wholesale_saleable
                    eta_unknown = False
                cases, _ = round_down_to_cases(available, product.case_pack)
                first = bridged.get(warehouse, 0) if pool == POOL_ON_HAND else 0
                extra_cases = min((cases or 0) - first, remaining)
                take = first + extra_cases
                if take > 0:
                    allocations.append(
                        LockAllocation(
                            warehouse=warehouse,
                            pool=pool,
                            cases=take,
                            quantity=float(take * product.case_pack),
                            available=available,
                            eta_unknown=eta_unknown,
                            **extra,
                        )
                    )
                    remaining -= extra_cases
        return allocations


def _coverage(
    product: ProductRow, warehouses: Iterable[str], fields: Sequence[str] = COVERAGE_FIELDS
) -> float:
    return sum(
        getattr(product.warehouses[w], field_name)
        for w in warehouses
        if w in product.warehouses
        for field_name in fields
    )


@dataclass(frozen=True)
class ExpectedPools:
    """One warehouse's lockable expected stock, split by whether it lands in
    time."""

    #: Lands within the current cover, or has no usable ETA (flagged).
    in_time: float = 0.0
    in_time_eta_unknown: bool = False
    #: Lands after the current cover runs out.
    late: float = 0.0
    #: The earliest late shipment — when e-commerce gets stock back.
    first_late: Optional[Arrival] = None


def _expected_pools(
    product: ProductRow, warehouse: str, cover_days: float, context: RuleContext
) -> ExpectedPools:
    """Unlocked expected stock at one warehouse, split into in-time and late.

    With no arrivals looked up at all, there is nothing — an unknown schedule is
    never assumed to be a good one. Each shipment contributes only its unlocked
    part, and the warehouse total is capped at the report's `wholesale_expected`
    (unlocked expected), taking shipments earliest-first so the cap trims the
    latest ones.
    """
    arrivals = context.expected_arrivals.get(f"{product.product_id}|{warehouse}")
    if not arrivals:
        return ExpectedPools()

    stock = product.warehouses.get(warehouse)
    budget = stock.wholesale_expected if stock else 0.0

    in_time = late = 0.0
    eta_unknown = False
    first_late: Optional[Arrival] = None
    # Dated shipments earliest first; undated ones last.
    for arrival in sorted(
        arrivals,
        key=lambda a: (not a.eta_known, a.days_until_delivery or 0),
    ):
        if arrival.unreliable:
            # Being received or long overdue: not lockable, and already taken
            # out of `wholesale_expected` by the pipeline (see pipeline.py).
            continue
        take = min(arrival.unlocked, budget)
        if take <= 0:
            continue
        budget -= take
        if arrival.arrives_within(cover_days):
            in_time += take
        elif not arrival.eta_known:
            # Recommended anyway, but flagged for someone to check.
            in_time += take
            eta_unknown = True
        else:
            late += take
            if first_late is None:
                first_late = arrival
    return ExpectedPools(in_time, eta_unknown, late, first_late)


def _late_details(allocation: LockAllocation) -> dict[str, float]:
    if not allocation.listing_risk or allocation.arrival_days is None:
        return {}
    return {
        "arrival_days": allocation.arrival_days,
        "stockout_gap_days": round(allocation.stockout_gap_days or 0.0, 1),
    }


def _reason(
    region: LockRegion,
    product: ProductRow,
    allocation: LockAllocation,
    assessment: LockAssessment,
    cover_days_target: int,
) -> str:
    cases = f"{allocation.cases:,} case" + ("s" if allocation.cases != 1 else "")
    if allocation.pool == POOL_EXPECTED:
        source = f"expected stock at {allocation.warehouse}"
    elif allocation.pool == POOL_EXPECTED_LATE:
        gap = round(allocation.stockout_gap_days or 0)
        source = (
            f"late expected stock at {allocation.warehouse} "
            f"(lands {allocation.arrival_date}, ~{gap:,} day{'s' if gap != 1 else ''} "
            "after cover runs out — adjust the live-stream listing)"
        )
    else:
        source = f"saleable stock at {allocation.warehouse}"
    text = (
        f"{region.name} lock cover {assessment.cover_days:,.1f} days vs "
        f"{cover_days_target} required "
        f"({region.demand_share:.0%} of {product.demand_daily:,.0f}/day); "
        f"short {assessment.gap:,.0f} pcs; lock {cases} against {source}"
    )
    if allocation.eta_unknown:
        text += f" ({ETA_UNKNOWN})"
    if allocation.pool == POOL_ON_HAND and assessment.bridge_cover_days is not None:
        text += tr(
            f"；期货锁定还没到货，现有库存只够 {assessment.bridge_cover_days:,.1f} 天，锁好后调到电商仓",
            f"; expected locks haven't landed and usable stock lasts {assessment.bridge_cover_days:,.1f} days — transfer to e-com once locked",
        )
    return text


def _bridge_reason(
    region: LockRegion,
    allocation: LockAllocation,
    cover_days: float,
    days: float,
    daily_demand: float,
    expected_locked: float,
    gap: float,
) -> str:
    return tr(
        f"{region.name} 期货已锁 {expected_locked:,.0f} 件但还没到货；电商仓 + 已锁现货只够 {cover_days:,.1f} 天"
        f"（需要 {days:,.0f} 天，日需求 {daily_demand:,.1f} 件），缺 {gap:,.0f} 件；"
        f"先从 {allocation.warehouse} 批发现货锁 {allocation.cases:,} 箱，锁好后调到电商仓",
        f"{region.name} has {expected_locked:,.0f} pcs locked on expected stock that hasn't landed; e-com + on-hand "
        f"locks cover {cover_days:,.1f} days vs {days:,.0f} required ({daily_demand:,.1f}/day), short {gap:,.0f} pcs; "
        f"lock {allocation.cases:,} case{'s' if allocation.cases != 1 else ''} of saleable stock at "
        f"{allocation.warehouse}, then transfer to e-com",
    )


def arrival_lookup_candidates(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    regions: Sequence[LockRegion] = DEFAULT_REGIONS,
    cover_days: int = COVER_DAYS,
) -> set[tuple[str, str]]:
    """(product_id, warehouse) pairs worth an arrival lookup.

    Only products short of cover in a region, at warehouses holding expected
    stock — so a run makes tens of calls rather than hundreds.
    """
    candidates: set[tuple[str, str]] = set()
    for product in products:
        if not product.demand_daily:
            continue
        for region in regions:
            in_play = [w for w in region.warehouses if w in warehouses]
            daily_demand = region.demand_share * product.demand_daily
            if cover_days * daily_demand - _coverage(product, in_play) <= 0:
                continue
            for warehouse in in_play:
                if product.warehouses[warehouse].wholesale_expected > 0:
                    candidates.add((product.product_id, warehouse))
    return candidates


def parse_arrival(row: dict, today: Optional[date] = None) -> Arrival:
    """Build an Arrival from one API shipment row.

    `expectedDays` is transit *duration* (deliveryDate minus departureDate), not
    time until arrival, so the days-until figure is derived from `deliveryDate`.
    A shipment already overdue reads as 0 days out, i.e. it counts as arriving.
    """
    today = today or date.today()
    delivery_raw = row.get("deliveryDate") or ""
    days: Optional[float] = None
    overdue = 0.0
    if delivery_raw:
        try:
            delivered = datetime.fromisoformat(delivery_raw).date()
            days = max((delivered - today).days, 0)
            overdue = max((today - delivered).days, 0)
        except ValueError:
            days = None
    code = row.get("transportOrderStatus")
    return Arrival(
        # `totalQty` reads 0 on every row despite the portal's grid using it.
        quantity=float(row.get("quantityExpected") or 0),
        days_until_delivery=days,
        delivery_date=delivery_raw[:10],
        transport_order=str(row.get("transportOrderNumber") or ""),
        status=str(row.get("transportOrderStatusName") or ""),
        quantity_locked=float(row.get("quantityLock") or 0),
        status_code=int(code) if isinstance(code, (int, float)) else None,
        days_overdue=float(overdue),
    )


#: Transport-order status "Receiving" (the portal spells it "Receiveing"):
#: the goods are being checked in, and the portal won't lock against them.
STATUS_RECEIVING = 25

#: A shipment more than this many days past its delivery date isn't trusted
#: to be coming (2026-10-08: one still "In Transit" was due 2024-04-09).
MAX_OVERDUE_DAYS = 15


def is_unreliable(arrival: Arrival, max_overdue_days: float = MAX_OVERDUE_DAYS) -> bool:
    return arrival.status_code == STATUS_RECEIVING or arrival.days_overdue > max_overdue_days


def mark_unreliable(arrivals: dict, max_overdue_days: float = MAX_OVERDUE_DAYS) -> dict:
    """The same arrivals, each flagged `unreliable` where it applies."""
    from dataclasses import replace

    return {
        key: [replace(a, unreliable=is_unreliable(a, max_overdue_days)) for a in rows]
        for key, rows in arrivals.items()
    }


def blocked_summary(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    expected_arrivals: Optional[dict] = None,
    rule: Optional[LockCoverRule] = None,
) -> dict[str, int]:
    """How many coverage gaps were skipped, by reason."""
    rule = rule or LockCoverRule()
    context = RuleContext(
        warehouses=list(warehouses), expected_arrivals=expected_arrivals or {}
    )
    counts: dict[str, int] = {}
    for product in products:
        for assessment in rule.assess(product, context):
            if not assessment.viable and assessment.blocked_reason:
                counts[assessment.blocked_reason] = (
                    counts.get(assessment.blocked_reason, 0) + 1
                )
    return counts


@dataclass(frozen=True)
class ListingAlert:
    """One product x region whose lock leans on late expected stock, so
    e-commerce will run out before it lands — the live-stream listing needs
    adjusting so it doesn't keep selling through the gap."""

    product_id: str
    sku: str
    region: str
    warehouses: tuple[str, ...]
    cover_days: float
    stockout_date: str
    arrival_date: str
    stockout_gap_days: float
    quantity: float
    cases: int
    sales_rank: Optional[int] = None


def stockout_date(arrival_date: str, stockout_gap_days: float) -> str:
    """When e-commerce runs out: the late shipment's delivery date, minus the
    days it lands after cover is gone. "" when there's no date to anchor on."""
    if not arrival_date:
        return ""
    landed = date.fromisoformat(arrival_date)
    return (landed - timedelta(days=round(stockout_gap_days))).isoformat()


def listing_alerts(decisions: Iterable[Decision]) -> list[ListingAlert]:
    """`listing_risk` decisions rolled up to one row per product x region,
    best seller first.

    Where a region's late lock spans more than one warehouse, the earliest
    arrival is the one that ends the stockout, so it sets the dates.
    """
    grouped: dict[tuple[str, str], list[Decision]] = {}
    for decision in decisions:
        if decision.listing_risk:
            grouped.setdefault((decision.product_id, decision.to_warehouse or ""), []).append(
                decision
            )

    alerts: list[ListingAlert] = []
    for (product_id, region), rows in grouped.items():
        first = min(rows, key=lambda d: d.details.get("arrival_days", 0.0))
        gap = first.details.get("stockout_gap_days", 0.0)
        arrival = first.arrival_date or ""
        stockout = stockout_date(arrival, gap)
        alerts.append(
            ListingAlert(
                product_id=product_id,
                sku=first.sku,
                region=region,
                warehouses=tuple(dict.fromkeys(d.from_warehouse or "" for d in rows)),
                cover_days=first.details.get("cover_days", 0.0),
                stockout_date=stockout,
                arrival_date=arrival,
                stockout_gap_days=gap,
                quantity=sum(d.quantity or 0 for d in rows),
                cases=sum(d.quantity_cases or 0 for d in rows),
                sales_rank=first.sales_rank,
            )
        )
    alerts.sort(key=lambda a: (a.sales_rank is None, a.sales_rank or 0, a.region))
    return alerts
