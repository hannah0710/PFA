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
for next time. `cli.py` treats that case like a blocked one for reporting
purposes — the decision it produced still gets built (it's real, and still
lands in `decisions.xlsx`'s row count), but it's kept out of the Actions
sheet and surfaced on Attention instead, next to the blocked rows, so a
"go do this" list doesn't include a movement that solves nothing.

Region names ("NJ", "CA") match `LockRegion.name`; a retail-cover target's
`warehouse` ("NJ(Heller)" / "CA") is mapped onto the same two names so a
product's transfer and lock pictures line up side by side under one region.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Optional, Sequence

from pfa_tools.tools.restock.models import ProductRow
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.lock_cover import (
    ACTION as LOCK_STOCK,
    LockAssessment,
    LockCoverRule,
    LockRegion,
)
from pfa_tools.tools.restock.rules.retail_cover import (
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


@dataclass(frozen=True)
class Tiers:
    """The day thresholds behind P0/P1/P2/PX, tunable from the settings page."""

    transfer_p0: float = TRANSFER_P0_DAYS
    transfer_p1: float = TRANSFER_P1_DAYS
    lock_p0: float = LOCK_P0_DAYS
    lock_p1: float = LOCK_P1_DAYS
    px_supply_days: float = PX_SUPPLY_DAYS


DEFAULT_TIERS = Tiers()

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
    def transfer_needs_attention(self) -> bool:
        """The transfer side belongs on the Attention sheet, not Actions.

        True when R1 couldn't turn the gap into a decision at all, *or* it
        did but the region's own locked source is PX-thin — a movement that
        drains a source too thin to cover a week doesn't read as "handled",
        it reads as the same upstream problem PX names everywhere else
        (nothing was bought/locked in time), so it gets the same treatment:
        flagged for a person, not left in Actions looking closed.
        """
        return self.transfer_assessment is not None and (
            not self.transfer_assessment.viable or self.transfer_priority == PX
        )

    @property
    def lock_needs_attention(self) -> bool:
        """The lock side belongs on the Attention sheet — see
        `transfer_needs_attention`, same reasoning for R2."""
        return self.lock_assessment is not None and (
            not self.lock_assessment.viable or self.lock_priority == PX
        )

    @property
    def needs_attention(self) -> bool:
        """A real gap that either never reached Actions, or did but is PX —
        see `transfer_needs_attention`/`lock_needs_attention`. Not the same
        test as `combined == PX`: a PX transfer next to a healthy P2 lock
        still needs the lock row surfaced on its own if it's later blocked,
        even though the combined tier reads P2.
        """
        return self.transfer_needs_attention or self.lock_needs_attention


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
    tiers: Tiers = DEFAULT_TIERS,
) -> str:
    if assessment is None:
        return NONE
    source = _locked_transfer_source(product, target)
    if source < tiers.px_supply_days * daily_demand:
        return PX
    days = assessment.cover_days
    if days < tiers.transfer_p0:
        return P0
    if days < tiers.transfer_p1:
        return P1
    return P2


def _classify_lock(
    assessment: Optional[LockAssessment],
    product: ProductRow,
    region: LockRegion,
    warehouses: Sequence[str],
    daily_demand: float,
    tiers: Tiers = DEFAULT_TIERS,
) -> str:
    if assessment is None:
        return NONE
    if assessment.bridge_only:
        # Expected stock can't bridge the wait for expected stock.
        source = sum(
            product.warehouses[w].wholesale_saleable
            for w in region.warehouses
            if w in warehouses and w in product.warehouses
        )
    else:
        source = _unlocked_lock_source(product, region, warehouses)
    if source < tiers.px_supply_days * daily_demand:
        # This used to be its own "45 days and thin supply" early-warning
        # tier, separate from PX's zero-ish check. Once PX itself became "the
        # rest wouldn't cover a week even fully drained" (rather than a flat
        # small number), the two conditions collapsed into the same test —
        # PX now fires earlier than that tier ever did, so keeping both would
        # have made the 45-day tier dead code.
        return PX
    # A bridge is about e-commerce running out now, so it is ranked on the
    # transfer thresholds; the 2-month gap on the lock ones. The worse wins.
    bridge = assessment.bridge_cover_days
    bridge_tier = P2
    if bridge is not None:
        bridge_tier = P0 if bridge < tiers.transfer_p0 else P1 if bridge < tiers.transfer_p1 else P2
    if assessment.bridge_only:
        return bridge_tier
    days = assessment.cover_days
    lock_tier = P0 if days < tiers.lock_p0 else P1 if days < tiers.lock_p1 else P2
    return min(bridge_tier, lock_tier, key=lambda t: RANK[t])


def assess_priorities(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    expected_arrivals: Optional[dict] = None,
    retail_rule: Optional[RetailCoverRule] = None,
    lock_rule: Optional[LockCoverRule] = None,
    tiers: Tiers = DEFAULT_TIERS,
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
        if not product.demand_daily:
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
                transfer_daily_demand = target.demand_share * product.demand_daily
                transfer_priority = _classify_transfer(
                    transfer_assessment, product, target, transfer_daily_demand, tiers
                )
            else:
                transfer_assessment, transfer_priority = None, NONE

            lock_daily_demand = region.demand_share * product.demand_daily
            lock_priority = _classify_lock(
                lock_assessment, product, region, context.warehouses, lock_daily_demand, tiers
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

    Usually P0/P1/P2 — a decision only exists when its assessment was viable
    (something rounded up to at least a case), and most of the time a source
    that thin doesn't round up to anything. But it can: a source can clear
    one case and still be PX (its *raw* pieces are short of a week's demand
    — see `_classify_transfer`/`_classify_lock`). The caller (`cli.py`) uses
    this to keep those out of Actions — see `RegionPriority.needs_attention`
    — so this function has to answer PX honestly rather than assume it away.
    """
    if decision.priority is not None:
        return decision.priority
    entry = index.get((decision.product_id, decision_region(decision)))
    if entry is None:
        return NONE
    return entry.transfer_priority if decision.action == REPLENISH_RETAIL else entry.lock_priority


def attention_rows(priorities: Sequence[RegionPriority]) -> list[RegionPriority]:
    """Region pictures with a real gap Actions can't show cleanly: either
    R1/R2 found nothing to draw on, or they did but it's PX (see
    `RegionPriority.needs_attention`) — `cli.py` keeps those decisions out of
    Actions and relies on this list to be where they land instead."""
    return [p for p in priorities if p.needs_attention]


def decision_tier_counts(
    decisions, index: dict[tuple[str, str], RegionPriority]
) -> "Counter[str]":
    """How many Actions rows landed in each tier. Reads P0/P1/P2 as long as
    `decisions` already excludes PX — `cli.py` filters those out (to
    `attention_rows`) before calling this; this function just counts
    whatever `priority_for_decision` returns, it doesn't filter anything
    itself."""
    return Counter(priority_for_decision(d, index) for d in decisions)


def attention_tier_counts(priorities: Sequence[RegionPriority]) -> "Counter[str]":
    """How many sides (transfer, lock) land on the Attention sheet in each
    tier — one count per side, matching `rp.transfer_needs_attention` /
    `rp.lock_needs_attention` (blocked, or viable-but-PX) so this always
    agrees with the rows `_write_attention`/the HTML Attention panel list."""
    counts: Counter[str] = Counter()
    for rp in attention_rows(priorities):
        if rp.transfer_needs_attention:
            counts[rp.transfer_priority] += 1
        if rp.lock_needs_attention:
            counts[rp.lock_priority] += 1
    return counts
