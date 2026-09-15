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
last until the expected stock lands?** If an incoming shipment arrives inside the
current cover, it carries the lock and the saleable stock stays with the
wholesale team. Otherwise the lock goes on stock in the building.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Iterable, Optional, Sequence

from restock_advisor.models import Decision, ProductRow
from restock_advisor.rules.base import RuleContext
from restock_advisor.rules.cases import round_down_to_cases, round_up_to_cases

ACTION = "LOCK_STOCK"

#: "2 months" of supply.
COVER_DAYS = 60

POOL_ON_HAND = "on-hand"
POOL_EXPECTED = "expected"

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
    ):
        total_share = sum(r.demand_share for r in regions)
        if regions and abs(total_share - 1.0) > 0.001:
            raise ValueError(
                "demand shares must sum to 1.0, got "
                f"{total_share:.3f} across {[r.name for r in regions]}"
            )
        self.regions = tuple(regions)
        self.cover_days = cover_days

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
        if not product.avg_daily_7d:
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
        warehouses = [w for w in region.warehouses if w in context.warehouses]
        daily_demand = region.demand_share * product.avg_daily_7d
        coverage = _coverage(product, warehouses)
        required = self.cover_days * daily_demand
        gap = required - coverage
        if gap <= 0:
            return None

        cover_days = coverage / daily_demand
        need_cases, _ = round_up_to_cases(gap, product.case_pack)
        assessment = LockAssessment(
            region=region.name,
            gap=gap,
            need_cases=need_cases or 0,
            cover_days=cover_days,
            allocations=self._allocate(
                product, warehouses, need_cases, cover_days, context
            ),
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
                reason=_reason(region, product, allocation, assessment, self.cover_days),
                details={**shared, "source_available": allocation.available},
            )
            for allocation in assessment.allocations
        ]
        return assessment

    def _allocate(
        self,
        product: ProductRow,
        warehouses: Sequence[str],
        need_cases: Optional[int],
        cover_days: float,
        context: RuleContext,
    ) -> list[LockAllocation]:
        if not need_cases:
            return []

        expected = {
            w: _qualifying_expected(product, w, cover_days, context) for w in warehouses
        }
        # An incoming shipment that lands in time carries the lock, leaving the
        # saleable stock with the wholesale team.
        pools = (
            [POOL_EXPECTED, POOL_ON_HAND]
            if any(qty for qty, _ in expected.values())
            else [POOL_ON_HAND, POOL_EXPECTED]
        )

        allocations: list[LockAllocation] = []
        remaining = need_cases
        for pool in pools:
            for warehouse in warehouses:
                if pool == POOL_EXPECTED:
                    available, eta_unknown = expected[warehouse]
                else:
                    available = product.warehouses[warehouse].wholesale_saleable
                    eta_unknown = False
                cases, _ = round_down_to_cases(available, product.case_pack)
                take = min(cases or 0, remaining)
                if take > 0:
                    allocations.append(
                        LockAllocation(
                            warehouse=warehouse,
                            pool=pool,
                            cases=take,
                            quantity=float(take * product.case_pack),
                            available=available,
                            eta_unknown=eta_unknown,
                        )
                    )
                    remaining -= take
                if remaining == 0:
                    return allocations
        return allocations


def _coverage(product: ProductRow, warehouses: Iterable[str]) -> float:
    return sum(
        getattr(product.warehouses[w], field_name)
        for w in warehouses
        if w in product.warehouses
        for field_name in COVERAGE_FIELDS
    )


def _qualifying_expected(
    product: ProductRow, warehouse: str, cover_days: float, context: RuleContext
) -> tuple[float, bool]:
    """Expected stock that lands before the current commitment runs out.

    Returns (quantity, any_eta_unknown). With no arrivals looked up at all, the
    answer is zero — an unknown schedule is never assumed to be a good one.
    """
    arrivals = context.expected_arrivals.get(f"{product.product_id}|{warehouse}")
    if not arrivals:
        return 0.0, False

    quantity = 0.0
    eta_unknown = False
    for arrival in arrivals:
        if arrival.arrives_within(cover_days):
            quantity += arrival.quantity
        elif not arrival.eta_known:
            # Recommended anyway, but flagged for someone to check.
            quantity += arrival.quantity
            eta_unknown = True
    return quantity, eta_unknown


def _reason(
    region: LockRegion,
    product: ProductRow,
    allocation: LockAllocation,
    assessment: LockAssessment,
    cover_days_target: int,
) -> str:
    cases = f"{allocation.cases:,} case" + ("s" if allocation.cases != 1 else "")
    source = (
        f"expected stock at {allocation.warehouse}"
        if allocation.pool == POOL_EXPECTED
        else f"saleable stock at {allocation.warehouse}"
    )
    text = (
        f"{region.name} lock cover {assessment.cover_days:,.1f} days vs "
        f"{cover_days_target} required "
        f"({region.demand_share:.0%} of {product.avg_daily_7d:,.0f}/day); "
        f"short {assessment.gap:,.0f} pcs; lock {cases} against {source}"
    )
    if allocation.eta_unknown:
        text += f" ({ETA_UNKNOWN})"
    return text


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
        if not product.avg_daily_7d:
            continue
        for region in regions:
            in_play = [w for w in region.warehouses if w in warehouses]
            daily_demand = region.demand_share * product.avg_daily_7d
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
    if delivery_raw:
        try:
            delivered = datetime.fromisoformat(delivery_raw).date()
            days = max((delivered - today).days, 0)
        except ValueError:
            days = None
    return Arrival(
        # `totalQty` reads 0 on every row despite the portal's grid using it.
        quantity=float(row.get("quantityExpected") or 0),
        days_until_delivery=days,
        delivery_date=delivery_raw[:10],
        transport_order=str(row.get("transportOrderNumber") or ""),
        status=str(row.get("transportOrderStatusName") or ""),
        quantity_locked=float(row.get("quantityLock") or 0),
    )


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
