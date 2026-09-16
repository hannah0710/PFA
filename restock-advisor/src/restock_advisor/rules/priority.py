"""Urgency tiers (PX / P0 / P1 / P2), layered on top of the R1/R2 assessments.

R1 (retail cover) and R2 (lock cover) answer "is there a gap, and can it be
closed today" for every product, every run. Neither says which gaps need a
person's attention *today* versus which can ride until tomorrow's run — on a
top-200 pull that's routinely a couple hundred gaps a day, most of which will
still be within tolerance next time this runs. This module ranks them:

  P0  cover is critically low right now
  P1  worth doing today, not on fire
  P2  a real gap, but there's runway
  PX  there's a real gap, but the source side doesn't have enough to make a
      difference — even drawing every last unit wouldn't cover a week of
      sales. Raising that as P0 just tells someone to go execute a
      transfer/lock that solves nothing; the actual problem is upstream
      (nothing was bought, or nothing was locked yet). So PX isn't "more
      urgent than P0" — it's "this lever doesn't fix it", which is why it
      ranks *below* P2 rather than above P0.
  ''  no gap, or no sales in the last 7 days to size one against

PX is deliberately independent of `blocked_reason` (`R1`/`R2`'s own "there was
nothing that rounded up to even one whole case" check — see those modules'
`BLOCKED_NO_LOCK`/`BLOCKED_NOTHING_LOCKABLE`; there is no minimum-size floor
above that any more — an earlier version dropped anything under 10 cases as
"not worth the labor", removed because that's an operational call better made
by whoever executes the movement than baked into the rule). PX asks a
different question: would fully draining the source even matter? In practice
`blocked_reason` and PX now coincide almost every time — if literally nothing
rounds up to a case, the source is certainly short of a week's demand too —
but they're still two different tests, and a region can be PX while its
side of R1/R2 was perfectly viable (see `needs_attention` below): a viable
1-case movement can still leave the *rest* of the source too thin to matter
for next time.

Region names ("NJ", "CA") match `LockRegion.name`; a retail-cover target's
`warehouse` ("NJ(Heller)" / "CA") is mapped onto the same two names so a
product's transfer and lock pictures line up side by side under one region.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Optional, Sequence

from restock_advisor.models import ProductRow
from restock_advisor.rules.base import RuleContext
from restock_advisor.rules.lock_cover import (
    ACTION as LOCK_STOCK,
    LockAssessment,
    LockCoverRule,
    LockRegion,
)
from restock_advisor.rules.retail_cover import (
    ACTION as REPLENISH_RETAIL,
    CoverAssessment,
    CoverTarget,
    RetailCoverRule,
)

PX = "PX"
P0 = "P0"
P1 = "P1"
P2 = "P2"
NONE = ""

#: Urgency order, most urgent first. PX sorts *after* P2 — see module
#: docstring: it isn't more urgent, it's a different kind of stuck.
RANK = {P0: 0, P1: 1, P2: 2, PX: 3, NONE: 4}

#: A source pool that couldn't cover a week of sales even fully drained isn't
#: a real lever — see module docstring.
PX_SUPPLY_DAYS = 7.0

TRANSFER_P0_DAYS = 3.0
TRANSFER_P1_DAYS = 7.0

LOCK_P0_DAYS = 14.0
LOCK_P1_DAYS = 30.0

#: A retail-cover target's `warehouse` -> the region name lock-cover uses for
#: the same demand line.
_TARGET_REGION = {"NJ(Heller)": "NJ", "CA": "CA"}


@dataclass(frozen=True)
class RegionPriority:
    """One product's urgency picture for one region: transfer, lock, combined."""

    product_id: str
    sku: str
    region: str
    transfer_priority: str
    transfer_assessment: Optional[CoverAssessment]
    lock_priority: str
    lock_assessment: Optional[LockAssessment]
    #: 1-based rank by last-7-day sales among the products this run covered —
    #: same numbering as `Decision.sales_rank` and the Top Sellers sheet.
    sales_rank: Optional[int] = None

    @property
    def combined(self) -> str:
        return min(self.transfer_priority, self.lock_priority, key=lambda p: RANK[p])

    @property
    def needs_attention(self) -> bool:
        """A real gap that R1/R2 couldn't turn into an executable decision.

        True whenever either side is blocked — those rows never reach the
        Actions sheet on their own, so this is what the Attention sheet keys
        off of: it is *not* the same test as `combined == PX` (a PX transfer
        next to a healthy P2 lock still needs the lock row surfaced, even
        though the combined tier reads P2).
        """
        return bool(
            (self.transfer_assessment is not None and not self.transfer_assessment.viable)
            or (self.lock_assessment is not None and not self.lock_assessment.viable)
        )


def _locked_transfer_source(product: ProductRow, target: CoverTarget) -> float:
    """Everything R1 could draw on for this target: locked-but-not-yet-moved
    stock at each warehouse in its supply chain (Heller before Ethel)."""
    return sum(
        product.warehouses[w].wholesale_locked_local
        for w in target.supply_chain()
        if w in product.warehouses
    )


def _unlocked_lock_source(
    product: ProductRow, region: LockRegion, warehouses: Sequence[str]
) -> float:
    """Everything R2 could lock for this region: unlocked on-hand plus
    unlocked incoming, at the warehouses this pull actually has."""
    return sum(
        product.warehouses[w].wholesale_saleable + product.warehouses[w].wholesale_expected
        for w in region.warehouses
        if w in warehouses and w in product.warehouses
    )


def _classify_transfer(
    assessment: Optional[CoverAssessment],
    product: ProductRow,
    target: CoverTarget,
    daily_demand: float,
) -> str:
    if assessment is None:
        return NONE
    source = _locked_transfer_source(product, target)
    if source < PX_SUPPLY_DAYS * daily_demand:
        return PX
    days = assessment.cover_days
    if days < TRANSFER_P0_DAYS:
        return P0
    if days < TRANSFER_P1_DAYS:
        return P1
    return P2


def _classify_lock(
    assessment: Optional[LockAssessment],
    product: ProductRow,
    region: LockRegion,
    warehouses: Sequence[str],
    daily_demand: float,
) -> str:
    if assessment is None:
        return NONE
    source = _unlocked_lock_source(product, region, warehouses)
    if source < PX_SUPPLY_DAYS * daily_demand:
        # This used to be its own "45 days and thin supply" early-warning
        # tier, separate from PX's zero-ish check. Once PX itself became "the
        # rest wouldn't cover a week even fully drained" (rather than a flat
        # small number), the two conditions collapsed into the same test —
        # PX now fires earlier than that tier ever did, so keeping both would
        # have made the 45-day tier dead code.
        return PX
    days = assessment.cover_days
    if days < LOCK_P0_DAYS:
        return P0
    if days < LOCK_P1_DAYS:
        return P1
    return P2


def assess_priorities(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    expected_arrivals: Optional[dict] = None,
    retail_rule: Optional[RetailCoverRule] = None,
    lock_rule: Optional[LockCoverRule] = None,
) -> list[RegionPriority]:
    """One `RegionPriority` per product per region with a real gap on either
    side. A product with no gap anywhere, or no sales in the last 7 days,
    contributes nothing — there is no priority to assign.
    """
    retail_rule = retail_rule or RetailCoverRule()
    lock_rule = lock_rule or LockCoverRule()
    context = RuleContext(
        warehouses=list(warehouses), expected_arrivals=expected_arrivals or {}
    )
    # Same numbering as `rules.engine.build_context` — `products` here is
    # expected to already be in sales-rank order (the caller's `top_n` /
    # `rank_by_sales` result), so this is a relabelling, not a re-sort.
    ranks = {p.product_id: i for i, p in enumerate(products, start=1)}
    targets_by_warehouse = {t.warehouse: t for t in retail_rule.targets}
    regions_by_name = {r.name: r for r in lock_rule.regions}

    results: list[RegionPriority] = []
    for product in products:
        if not product.avg_daily_7d:
            continue

        transfer_by_region: dict[str, tuple[CoverAssessment, CoverTarget]] = {}
        for assessment in retail_rule.assess(product, context):
            target = targets_by_warehouse.get(assessment.warehouse)
            if target is None:
                continue
            region_name = _TARGET_REGION.get(assessment.warehouse, assessment.warehouse)
            transfer_by_region[region_name] = (assessment, target)

        lock_by_region: dict[str, LockAssessment] = {
            a.region: a for a in lock_rule.assess(product, context)
        }

        for region_name, region in regions_by_name.items():
            transfer_entry = transfer_by_region.get(region_name)
            lock_assessment = lock_by_region.get(region_name)
            if transfer_entry is None and lock_assessment is None:
                continue

            if transfer_entry is not None:
                transfer_assessment, target = transfer_entry
                transfer_daily_demand = target.demand_share * product.avg_daily_7d
                transfer_priority = _classify_transfer(
                    transfer_assessment, product, target, transfer_daily_demand
                )
            else:
                transfer_assessment, transfer_priority = None, NONE

            lock_daily_demand = region.demand_share * product.avg_daily_7d
            lock_priority = _classify_lock(
                lock_assessment, product, region, context.warehouses, lock_daily_demand
            )

            results.append(
                RegionPriority(
                    product_id=product.product_id,
                    sku=product.sku,
                    region=region_name,
                    transfer_priority=transfer_priority,
                    transfer_assessment=transfer_assessment,
                    lock_priority=lock_priority,
                    lock_assessment=lock_assessment,
                    sales_rank=ranks.get(product.product_id),
                )
            )
    return results


def index_by_product_region(
    priorities: Sequence[RegionPriority],
) -> dict[tuple[str, str], RegionPriority]:
    return {(p.product_id, p.region): p for p in priorities}


def decision_region(decision) -> str:
    """The region key a decision belongs to, whichever rule produced it."""
    if decision.action == REPLENISH_RETAIL:
        return _TARGET_REGION.get(decision.to_warehouse or "", decision.to_warehouse or "")
    return decision.to_warehouse or ""


def priority_for_decision(
    decision, index: dict[tuple[str, str], RegionPriority]
) -> str:
    """The urgency tier of the rule that produced this decision.

    Always P0/P1/P2 in practice — a decision only exists when its assessment
    was viable, and PX by definition means nothing was viable to draw on.
    """
    entry = index.get((decision.product_id, decision_region(decision)))
    if entry is None:
        return NONE
    return entry.transfer_priority if decision.action == REPLENISH_RETAIL else entry.lock_priority


def attention_rows(priorities: Sequence[RegionPriority]) -> list[RegionPriority]:
    """Region pictures with a real gap that produced no executable decision —
    the SKUs Actions can't show because R1/R2 found nothing to draw on."""
    return [p for p in priorities if p.needs_attention]


def decision_tier_counts(
    decisions, index: dict[tuple[str, str], RegionPriority]
) -> "Counter[str]":
    """How many Actions rows landed in each tier — always P0/P1/P2 in
    practice (see `priority_for_decision`), for the run summary and manifest."""
    return Counter(priority_for_decision(d, index) for d in decisions)


def attention_tier_counts(priorities: Sequence[RegionPriority]) -> "Counter[str]":
    """How many blocked sides (transfer, lock) fall in each tier — one count
    per side, matching the rows `_write_attention`/the HTML Attention panel
    list, so a summary count and the sheet it summarizes never disagree."""
    counts: Counter[str] = Counter()
    for rp in attention_rows(priorities):
        if rp.transfer_assessment is not None and not rp.transfer_assessment.viable:
            counts[rp.transfer_priority] += 1
        if rp.lock_assessment is not None and not rp.lock_assessment.viable:
            counts[rp.lock_priority] += 1
    return counts
