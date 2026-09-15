"""Playbook rule 1 — retail cover shortfall, served from locked wholesale stock.

Retail demand splits NJ 70% / CA 30%. Stock that can serve e-commerce orders
must cover 14 days at NJ(Heller) and 10 days at CA, measured against average
daily sales over the last 7 days. That gives the *demand* side.

The *supply* side is wholesale stock locked at a warehouse that can feed the
destination. Heller draws on its own locked pool first and falls back to Ethel,
because Heller→Heller is a shorter move than Ethel→Heller; CA draws only on CA,
since NJ→CA is not the short hop that priority is about.

Details of the spec that are easy to get wrong, and are deliberate here:

* **Heller only for NJ demand.** Ethel is a bulk warehouse, not a retail one —
  goods have to physically sit in Heller to serve e-commerce orders, so stock at
  Ethel never counts as *available*. It can only be a *source*. The 70% is NJ's
  share of demand, not of the warehouses.
* **Incoming counts as available.** Both retail orders awaiting receipt and
  e-commerce transfers awaiting receipt are already on their way into that
  warehouse, so a product with stock arriving isn't short.
* **Locked means approved.** Pending-approval locks can't be moved yet, so they
  don't count toward what a transfer may draw on.
* **Rounding goes both ways.** The gap rounds *up* to a whole case; what a pool
  can supply rounds *down*, so every movement is whole cases.
* **The 10-case floor is judged on the whole need**, not on each movement. A
  12-case need split 6/6 across two pools survives; a 9-case single movement
  doesn't.

`Decision.details` mixes two scopes: `shortfall`, `unfilled` and `need_cases`
describe the *need* and therefore repeat across the rows of a split, while
`locked_available` describes the row's own source. Summing `unfilled` down a
column would double-count a split need.
"""

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from restock_advisor.models import Decision, ProductRow
from restock_advisor.rules.base import RuleContext

ACTION = "REPLENISH_RETAIL"

#: Moves smaller than this cost more to execute than they return.
MIN_TRANSFER_CASES = 10

BLOCKED_NO_LOCK = "nothing locked"
BLOCKED_BELOW_FLOOR = f"below the {MIN_TRANSFER_CASES}-case minimum"


@dataclass(frozen=True)
class CoverTarget:
    """A retail warehouse's cover requirement and where its stock comes from.

    `sources` is tried in order, so put the shortest move first. It defaults to
    the warehouse itself, i.e. a site that feeds itself.
    """

    warehouse: str
    required_days: float
    demand_share: float
    sources: tuple[str, ...] = ()

    def supply_chain(self) -> tuple[str, ...]:
        return self.sources or (self.warehouse,)


DEFAULT_TARGETS: tuple[CoverTarget, ...] = (
    CoverTarget("NJ(Heller)", 14, 0.70, sources=("NJ(Heller)", "NJ(Ethel)")),
    CoverTarget("CA", 10, 0.30),
)


@dataclass(frozen=True)
class Allocation:
    """One movement: cases drawn from one source pool."""

    source: str
    cases: int
    quantity: float
    locked: float


@dataclass
class CoverAssessment:
    """One warehouse's shortfall and what, if anything, can serve it."""

    warehouse: str
    shortfall: float
    need_cases: int
    allocations: list[Allocation] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    blocked_reason: Optional[str] = None

    @property
    def moving_cases(self) -> int:
        return sum(a.cases for a in self.allocations)

    @property
    def viable(self) -> bool:
        return bool(self.decisions)


class RetailCoverRule:
    """Flags retail cover shortfalls that locked wholesale stock can serve."""

    rule_id = "R1-retail-cover"
    priority = 10

    def __init__(
        self,
        targets: Sequence[CoverTarget] = DEFAULT_TARGETS,
        min_cases: int = MIN_TRANSFER_CASES,
    ):
        total_share = sum(t.demand_share for t in targets)
        if targets and abs(total_share - 1.0) > 0.001:
            # A mis-edited share would silently understate or overstate every
            # requirement, and nothing downstream would look wrong.
            raise ValueError(
                "demand shares must sum to 1.0, got "
                f"{total_share:.3f} across {[t.warehouse for t in targets]}"
            )
        self.targets = tuple(targets)
        self.min_cases = min_cases

    def evaluate(
        self, product: ProductRow, context: RuleContext
    ) -> Optional[list[Decision]]:
        """The `Rule` protocol method — only movements worth executing."""
        decisions = [
            decision
            for assessment in self.assess(product, context)
            for decision in assessment.decisions
        ]
        return decisions or None

    def assess(
        self, product: ProductRow, context: RuleContext
    ) -> list[CoverAssessment]:
        """Every shortfall, whether or not it can be served.

        `evaluate` filters this to the actionable ones; keeping the blocked ones
        inspectable is what lets a run say how many gaps it skipped and why,
        without re-deriving the arithmetic.
        """
        if not product.avg_daily_7d:
            # Nothing sold in the last 7 days, so there is no cover to require.
            # (The API reports sentinel stockout figures for these — 16,817
            # days — which must never be read as real.)
            return []

        return [
            assessment
            for target in self.targets
            if target.warehouse in context.warehouses
            for assessment in [self._assess_target(product, target)]
            if assessment is not None
        ]

    def _assess_target(
        self, product: ProductRow, target: CoverTarget
    ) -> Optional[CoverAssessment]:
        daily_demand = target.demand_share * product.avg_daily_7d
        required = target.required_days * daily_demand
        available = _available(product, target.warehouse)
        shortfall = required - available
        if shortfall <= 0:
            return None

        need_cases, _ = _round_up_to_cases(shortfall, product.case_pack)
        assessment = CoverAssessment(
            warehouse=target.warehouse,
            shortfall=shortfall,
            need_cases=need_cases or 0,
            allocations=_allocate(product, target, need_cases),
        )

        if assessment.moving_cases < self.min_cases:
            assessment.blocked_reason = (
                BLOCKED_NO_LOCK
                if not _any_locked(product, target)
                else BLOCKED_BELOW_FLOOR
            )
            return assessment

        cover_days = available / daily_demand
        moving = sum(a.quantity for a in assessment.allocations)
        unfilled = max(shortfall - moving, 0.0)
        shared = {
            "cover_days": round(cover_days, 2),
            "required_days": target.required_days,
            "daily_demand": round(daily_demand, 2),
            "available": available,
            "required": round(required, 2),
            "shortfall": round(shortfall, 2),
            "need_cases": assessment.need_cases,
            "unfilled": round(unfilled, 2),
        }
        assessment.decisions = [
            Decision(
                sku=product.sku,
                product_id=product.product_id,
                action=ACTION,
                quantity=allocation.quantity,
                quantity_cases=allocation.cases,
                from_warehouse=allocation.source,
                to_warehouse=target.warehouse,
                rule_id=self.rule_id,
                reason=_reason(
                    target, product, cover_days, daily_demand, shortfall,
                    allocation, unfilled,
                ),
                details={**shared, "locked_available": allocation.locked},
            )
            for allocation in assessment.allocations
        ]
        return assessment


def _allocate(
    product: ProductRow, target: CoverTarget, need_cases: Optional[int]
) -> list[Allocation]:
    """Draw the need from each source pool in turn, shortest move first."""
    if not need_cases:
        return []

    allocations: list[Allocation] = []
    remaining = need_cases
    for source in target.supply_chain():
        stock = product.warehouses.get(source)
        # Approved locks only — pending ones can't be moved yet.
        locked = stock.wholesale_locked_local if stock else 0.0
        cases, _ = _round_down_to_cases(locked, product.case_pack)
        take = min(cases or 0, remaining)
        if take > 0:
            allocations.append(
                Allocation(
                    source=source,
                    cases=take,
                    quantity=float(take * product.case_pack),
                    locked=locked,
                )
            )
            remaining -= take
        if remaining == 0:
            break
    return allocations


def _any_locked(product: ProductRow, target: CoverTarget) -> bool:
    return any(
        (product.warehouses[source].wholesale_locked_local > 0)
        for source in target.supply_chain()
        if source in product.warehouses
    )


def _reason(
    target: CoverTarget,
    product: ProductRow,
    cover_days: float,
    daily_demand: float,
    shortfall: float,
    allocation: Allocation,
    unfilled: float,
) -> str:
    cases = f"{allocation.cases:,} case" + ("s" if allocation.cases != 1 else "")
    text = (
        f"{target.warehouse} retail cover {cover_days:,.1f} days vs "
        f"{target.required_days:,.0f} required "
        f"({target.demand_share:.0%} of {product.avg_daily_7d:,.0f}/day "
        f"= {daily_demand:,.0f}/day); short {shortfall:,.0f} pcs; "
        f"moving {cases} from {allocation.locked:,.0f} locked at {allocation.source}"
    )
    if unfilled > 0:
        text += f" — {unfilled:,.0f} pcs still short"
    return text


def _available(product: ProductRow, warehouse: str) -> float:
    """On-hand plus inbound at one warehouse — stock that will serve orders there."""
    stock = product.warehouses.get(warehouse)
    if stock is None:
        # The warehouse exists in this pull but this product has no row for it.
        return 0.0
    return (
        stock.retail_saleable
        + stock.retail_wait_receive
        + stock.transfer_wait_receive
    )


def _round_up_to_cases(quantity: float, case_pack: float) -> tuple[Optional[int], float]:
    """The gap rounds up, so a transfer closes it rather than leaving a remainder."""
    if not case_pack or case_pack <= 0:
        return None, round(quantity, 2)
    cases = math.ceil(quantity / case_pack)
    return cases, float(cases * case_pack)


def _round_down_to_cases(quantity: float, case_pack: float) -> tuple[Optional[int], float]:
    """A pool rounds down, so a movement never exceeds it or breaks a case."""
    if not case_pack or case_pack <= 0:
        return None, round(quantity, 2)
    cases = math.floor(quantity / case_pack)
    return cases, float(cases * case_pack)


def blocked_summary(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    rule: Optional[RetailCoverRule] = None,
) -> dict[str, int]:
    """How many shortfalls were skipped, by reason.

    The two reasons mean different things — "nothing locked" is a sourcing
    problem someone may want to fix, "below the minimum" is a deliberate skip —
    so a run reports them apart rather than as one count.
    """
    rule = rule or RetailCoverRule()
    context = RuleContext(warehouses=list(warehouses))
    counts: dict[str, int] = {}
    for product in products:
        for assessment in rule.assess(product, context):
            if not assessment.viable and assessment.blocked_reason:
                counts[assessment.blocked_reason] = (
                    counts.get(assessment.blocked_reason, 0) + 1
                )
    return counts
