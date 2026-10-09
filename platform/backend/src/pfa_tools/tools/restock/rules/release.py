"""Playbook rule 3 — release locked stock back to wholesale.

R2 locks stock for e-commerce; this rule hands it back when e-commerce is
holding more than it needs. Per region (NJ / CA), against the same demand split
and the `demand_daily` rate from velocity.py:

```
locked      = approved locks: local + transfer + expected
e-com stock = retail saleable + locked
releasable  = locked, minus whatever R1 is moving into retail this run
              (still e-com stock, but not there to hand back)
```

* **2a — wholesale is out, and wholesale customers are waiting.** The region's
  wholesale saleable + expected is under one case, e-com stock covers more than
  45 days, *and* unconfirmed wholesale orders (DC Temu excluded) for this SKU
  ship from this region: release min(everything above 45 days, those orders),
  and flag that wholesale needs a production order. The orders come from the
  sale-stock page's order list (`RuleContext.uncommitted_wholesale`); without
  them 2a can't be checked and doesn't fire.
* **2b — locks far beyond any recent rate.** The locks alone cover more than
  180 days at the region's share of max(30-day average, 7-day average, last-2-
  days average): release everything above 120 days. The fastest of the three
  sizes it, so a product picking up again isn't released on a stale slow
  month, and a quiet weekend alone never triggers it.
* **Delisted** (velocity.py): no release decision — only a hint, "suspected
  delisted, N locked, suggest releasing N", for a person to confirm. The
  live-stream may only be skipping it for a while.

When 2a and 2b both fire, the larger release wins; they don't stack. SKUs
starting `OL` are e-commerce-only and never released.

Release order keeps Heller's stock with e-commerce longest: NJ releases from
Ethel before Heller. 2a releases on-hand first (local → transfer → expected,
warehouse by warehouse) since wholesale customers are waiting now; 2b releases
expected locks first across the region, then transfer, then on-hand, so the
stock e-commerce is selling from stays put. Whole cases, rounded down.

R2 and this rule rarely both act on a region in one run: 2a needs wholesale
empty (nothing for R2 to lock), and 2b needs over 180 days of locks at the
30-day rate, where R2 targets 60 days at the current rate.
"""

import math
from dataclasses import dataclass, replace
from typing import Optional, Sequence

from pfa_tools.tools.restock import velocity
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.cases import round_down_to_cases
from pfa_tools.tools.restock.rules.lock_cover import DEFAULT_REGIONS, LockRegion
from pfa_tools.tools.restock.rules.retail_cover import RetailCoverRule

ACTION = "RELEASE_LOCK"

#: SKUs with this prefix are e-commerce-only — never released to wholesale.
ECOM_ONLY_PREFIX = "OL"

WHOLESALE_OUT_KEEP_DAYS = 45
#: 2b, against the 30-day average: release when locks cover more than this...
SLOWING_TRIGGER_DAYS = 180
#: ...keeping this much.
SLOWING_KEEP_DAYS = 120

TRIGGER_WHOLESALE_OUT = "wholesale-out"
TRIGGER_SLOWING = "slowing"

POOL_LOCAL = "locked-local"
POOL_TRANSFER = "locked-transfer"
POOL_EXPECTED = "locked-expected"

#: (pool, WarehouseStock attribute), in release order within a warehouse.
_POOLS = (
    (POOL_LOCAL, "wholesale_locked_local"),
    (POOL_TRANSFER, "wholesale_locked_transfer"),
    (POOL_EXPECTED, "wholesale_locked_expected"),
)

#: 2b's pool order across the region: expected locks, then transfer, then
#: on-hand — see `_decisions`.
_SLOWING_POOL_RANK = {POOL_EXPECTED: 0, POOL_TRANSFER: 1, POOL_LOCAL: 2}

#: Warehouses in release order — the reverse of R2's lock order, so the
#: e-commerce warehouse keeps its stock longest.
RELEASE_ORDER = {"NJ": ("NJ(Ethel)", "NJ(Heller)"), "CA": ("CA",)}

HINT_PRODUCTION = "production"
HINT_DELISTED = "delisted"
HINT_DATA = "data"
HINT_EXPECTED = "expected"


@dataclass(frozen=True)
class ReleaseHint:
    """Something for a person to act on that isn't a release movement itself."""

    kind: str
    product_id: str
    sku: str
    region: str
    locked: float
    suggested_release: float
    sales_rank: Optional[int] = None
    #: HINT_DATA only: pieces locked beyond what's inbound.
    overlocked: float = 0.0
    #: HINT_DELISTED, once merged across regions: ((region, locked), ...).
    by_region: tuple = ()
    #: HINT_EXPECTED: ((transport order, delivery date, days overdue, status,
    #: unlocked pcs), ...) for each shipment left out of locking.
    shipments: tuple = ()


@dataclass
class ReleaseAssessment:
    region: str
    trigger: Optional[str]
    release_target: float
    ecom_days: Optional[float]
    decisions: list[Decision]
    hints: list[ReleaseHint]


class ReleaseRule:
    rule_id = "R3-release-lock"
    priority = 30

    def __init__(
        self,
        regions: Sequence[LockRegion] = DEFAULT_REGIONS,
        wholesale_out_keep_days: int = WHOLESALE_OUT_KEEP_DAYS,
        trigger_days: int = SLOWING_TRIGGER_DAYS,
        keep_days: int = SLOWING_KEEP_DAYS,
        retail_rule: Optional[RetailCoverRule] = None,
        cross_rule=None,
    ):
        self.regions = tuple(regions)
        self.wholesale_out_keep_days = wholesale_out_keep_days
        self.trigger_days = trigger_days
        self.keep_days = keep_days
        #: The R1 and R4 this run uses — what they move is netted out of what
        #: R3 may release, so they must be configured the same way.
        self.retail_rule = retail_rule
        self.cross_rule = cross_rule

    def evaluate(
        self, product: ProductRow, context: RuleContext
    ) -> Optional[list[Decision]]:
        decisions = [
            d for a in self.assess(product, context) for d in a.decisions
        ]
        return decisions or None

    def assess(
        self, product: ProductRow, context: RuleContext
    ) -> list[ReleaseAssessment]:
        if product.sku.upper().startswith(ECOM_ONLY_PREFIX):
            return []
        moving = _r1_moving(product, context, self.retail_rule)
        outbound = _cross_region_outbound(product, context, self.cross_rule)
        out = []
        for region in self.regions:
            warehouses = [w for w in region.warehouses if w in context.warehouses]
            if not warehouses:
                continue
            assessment = self._assess_region(
                product, region, warehouses, moving, outbound, context
            )
            if assessment is not None:
                out.append(assessment)
        return out

    def _assess_region(
        self,
        product: ProductRow,
        region: LockRegion,
        warehouses: Sequence[str],
        moving: dict[str, float],
        outbound: dict[tuple[str, str], float],
        context: RuleContext,
    ) -> Optional[ReleaseAssessment]:
        pools = _releasable_pools(product, region.name, warehouses, moving, outbound)
        releasable = sum(qty for _, _, qty in pools)
        if releasable <= 0:
            return None
        # Every approved lock is e-commerce stock, including what R1 is about
        # to move into retail — it changes pool, not owner. Only the release
        # *cap* (`releasable`) leaves R1's share out.
        # Locked stock leaving for the other region (R4) is no longer this
        # region's e-com stock.
        locked = sum(
            getattr(product.warehouses[w], attr)
            for w in warehouses
            if w in product.warehouses
            for _, attr in _POOLS
        ) - sum(
            qty for (w, pool), qty in outbound.items()
            if w in warehouses and pool == POOL_LOCAL
        )
        rank = context.ranks.get(product.product_id)
        status = product.velocity.status if product.velocity else velocity.NORMAL

        if status == velocity.DELISTED:
            hint = ReleaseHint(
                HINT_DELISTED, product.product_id, product.sku, region.name,
                locked=releasable, suggested_release=releasable, sales_rank=rank,
            )
            return ReleaseAssessment(region.name, None, 0.0, None, [], [hint])

        demand = region.demand_share * product.demand_daily
        demand_2b = region.demand_share * overhang_rate(product)
        if demand <= 0 and demand_2b <= 0:
            return None

        retail = sum(
            product.warehouses[w].retail_saleable
            for w in warehouses
            if w in product.warehouses
        )
        ecom = retail + locked
        wholesale = sum(
            product.warehouses[w].wholesale_saleable + product.warehouses[w].wholesale_expected
            for w in warehouses
            if w in product.warehouses
        )
        case = product.case_pack if product.case_pack > 0 else 1.0

        # (release target, trigger, days kept, cover days it was judged on,
        #  the daily rate behind them)
        candidates: list[tuple[float, str, int, float, float]] = []
        waiting = _uncommitted(context, product.product_id, region.name)
        if demand > 0:
            ecom_days = ecom / demand
            if wholesale < case and ecom_days > self.wholesale_out_keep_days and waiting > 0:
                # Enough whole cases to fill the waiting orders, never past 45 days.
                orders_need = math.ceil(waiting / case) * case
                candidates.append(
                    (min(ecom - self.wholesale_out_keep_days * demand, orders_need),
                     TRIGGER_WHOLESALE_OUT, self.wholesale_out_keep_days, ecom_days, demand)
                )
        if demand_2b > 0:
            lock_days = locked / demand_2b
            if lock_days > self.trigger_days:
                candidates.append(
                    (locked - self.keep_days * demand_2b, TRIGGER_SLOWING,
                     self.keep_days, lock_days, demand_2b)
                )
        if not candidates:
            return None

        target, trigger, keep_days, cover_days, demand = max(candidates)
        target = min(target, releasable)
        decisions = self._decisions(
            product, region, pools, target, trigger, keep_days, demand, ecom, cover_days, rank
        )
        hints = []
        if trigger == TRIGGER_WHOLESALE_OUT and decisions:
            hints.append(
                ReleaseHint(
                    HINT_PRODUCTION, product.product_id, product.sku, region.name,
                    locked=releasable,
                    suggested_release=sum(d.quantity or 0 for d in decisions),
                    sales_rank=rank,
                )
            )
        return ReleaseAssessment(region.name, trigger, target, cover_days, decisions, hints)

    def _decisions(
        self, product, region, pools, target, trigger, keep_days, demand, ecom, ecom_days, rank
    ) -> list[Decision]:
        need_cases, _ = round_down_to_cases(target, product.case_pack)
        if need_cases is None:
            return []
        remaining = need_cases
        decisions: list[Decision] = []
        if trigger == TRIGGER_SLOWING:
            # An overhang comes off what hasn't landed yet first: on-hand locks
            # are what e-commerce sells from until the expected stock arrives.
            # (2a keeps on-hand first — wholesale customers are waiting now.)
            pools = sorted(
                pools, key=lambda p: (_SLOWING_POOL_RANK[p[1]], pools.index(p))
            )
        for warehouse, pool, qty in pools:
            cases, _ = round_down_to_cases(qty, product.case_pack)
            take = min(cases or 0, remaining)
            if take <= 0:
                continue
            remaining -= take
            quantity = float(take * product.case_pack)
            decisions.append(
                Decision(
                    sku=product.sku,
                    product_id=product.product_id,
                    action=ACTION,
                    quantity=quantity,
                    quantity_cases=take,
                    from_warehouse=warehouse,
                    to_warehouse=region.name,
                    source_pool=pool,
                    rule_id=self.rule_id,
                    priority="P1" if trigger == TRIGGER_WHOLESALE_OUT else "P2",
                    reason=_reason(region, product, trigger, keep_days, ecom_days, demand, take, pool, warehouse),
                    details={
                        "cover_days": round(ecom_days, 2),
                        "required_days": float(keep_days),
                        "daily_demand": round(demand, 2),
                        "available": round(ecom, 2),
                        "shortfall": round(-target, 2),
                        "source_available": qty,
                    },
                )
            )
            if remaining == 0:
                break
        return decisions


def overhang_rate(product: ProductRow) -> float:
    """2b's daily rate: the fastest of the 30-day, 7-day and last-2-days
    averages. The 2-day figure is the raw one velocity.py read (s2/2, or s2
    when the latest day wasn't recorded) — not store-normalized, so it errs
    high, which here means releasing less."""
    recent = product.velocity.recent if product.velocity else product.sales_past_2d / 2
    return max(product.avg_daily_30d, product.avg_daily_7d, recent)


def _uncommitted(context: RuleContext, product_id: str, region: str) -> float:
    if context.uncommitted_wholesale is None:
        return 0.0
    return context.uncommitted_wholesale.get(f"{product_id}|{region}", 0.0)


def _r1_moving(
    product: ProductRow, context: RuleContext, rule: Optional[RetailCoverRule] = None
) -> dict[str, float]:
    """Locked-local stock R1 is moving into retail this run, by warehouse —
    it isn't there to release."""
    moving: dict[str, float] = {}
    rule = rule or RetailCoverRule()
    for assessment in rule.assess(product, RuleContext(warehouses=context.warehouses)):
        for allocation in assessment.allocations:
            moving[allocation.source] = moving.get(allocation.source, 0.0) + allocation.quantity
    return moving


def _cross_region_outbound(
    product: ProductRow, context: RuleContext, rule=None
) -> dict[tuple[str, str], float]:
    """{(warehouse, pool): qty} R4 ships out of each warehouse this run.

    Imported here, not at module top: cross_region imports lock/retail rules,
    and keeping this one-directional avoids a cycle."""
    from pfa_tools.tools.restock.rules.cross_region import CrossRegionRule

    rule = rule or CrossRegionRule()
    out: dict[tuple[str, str], float] = {}
    for d in rule.evaluate(product, context) or []:
        key = (d.from_warehouse or "", d.source_pool or "")
        out[key] = out.get(key, 0.0) + (d.quantity or 0)
    return out


def _releasable_pools(
    product: ProductRow,
    region: str,
    warehouses: Sequence[str],
    moving: dict[str, float],
    outbound: dict[tuple[str, str], float],
) -> list[tuple[str, str, float]]:
    """(warehouse, pool, qty) in release order."""
    order = [w for w in RELEASE_ORDER.get(region, tuple(warehouses)) if w in warehouses]
    pools = []
    for warehouse in order:
        stock = product.warehouses.get(warehouse)
        if stock is None:
            continue
        for pool, attr in _POOLS:
            qty = getattr(stock, attr)
            if pool == POOL_LOCAL:
                qty = max(
                    qty
                    - moving.get(warehouse, 0.0)
                    - outbound.get((warehouse, POOL_LOCAL), 0.0),
                    0.0,
                )
            if qty > 0:
                pools.append((warehouse, pool, qty))
    return pools


def _reason(region, product, trigger, keep_days, ecom_days, demand, cases, pool, warehouse) -> str:
    why = (
        f"wholesale has under a case at {region.name}; e-com stock covers {ecom_days:,.0f} days"
        if trigger == TRIGGER_WHOLESALE_OUT
        else (
            f"locks at {region.name} cover {ecom_days:,.0f} days at "
            f"max(30d, 7d, 2d) rate ({demand:,.1f}/day)"
        )
    )
    return (
        f"{why} — release {cases:,} case{'s' if cases != 1 else ''} of {pool} at "
        f"{warehouse}, keeping {keep_days} days"
    )


def order_lookup_candidates(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    regions: Sequence[LockRegion] = DEFAULT_REGIONS,
    keep_days: int = WHOLESALE_OUT_KEEP_DAYS,
) -> set[tuple[str, str]]:
    """(product_id, region) pairs where 2a could fire if wholesale orders are
    waiting — so only those get an order lookup.

    A superset of what 2a will act on: R1/R4 netting only shrinks e-com stock
    further, so nothing that passes later is missed here.
    """
    out: set[tuple[str, str]] = set()
    for product in products:
        if product.sku.upper().startswith(ECOM_ONLY_PREFIX):
            continue
        status = product.velocity.status if product.velocity else velocity.NORMAL
        if status == velocity.DELISTED or not product.demand_daily:
            continue
        case = product.case_pack if product.case_pack > 0 else 1.0
        for region in regions:
            whs = [w for w in region.warehouses if w in warehouses and w in product.warehouses]
            if not whs:
                continue
            stocks = [product.warehouses[w] for w in whs]
            wholesale = sum(s.wholesale_saleable + s.wholesale_expected for s in stocks)
            locked = sum(getattr(s, attr) for s in stocks for _, attr in _POOLS)
            ecom = sum(s.retail_saleable for s in stocks) + locked
            demand = region.demand_share * product.demand_daily
            if locked > 0 and wholesale < case and ecom > keep_days * demand:
                out.add((product.product_id, region.name))
    return out


def data_hints(
    products: Sequence[ProductRow], ranks: Optional[dict[str, int]] = None
) -> list[ReleaseHint]:
    """Warehouses whose expected stock is locked beyond what's inbound — the
    API reported negative unlocked expected, washed to 0 (see wash.py). Most
    likely a shipment that landed without its locks moving to on-hand."""
    return [
        ReleaseHint(
            HINT_DATA, p.product_id, p.sku, name,
            locked=stock.wholesale_locked_expected,
            suggested_release=0.0,
            sales_rank=(ranks or {}).get(p.product_id),
            overlocked=stock.wholesale_expected_overlocked,
        )
        for p in products
        for name, stock in p.warehouses.items()
        if stock.wholesale_expected_overlocked > 0
    ]


def expected_hints(
    products: Sequence[ProductRow],
    arrivals: dict,
    ranks: Optional[dict[str, int]] = None,
) -> list[ReleaseHint]:
    """One hint per product × warehouse with shipments that were left out of
    locking (`Arrival.unreliable`: being received, or long overdue). Lines of
    the same transport order are summed."""
    out: list[ReleaseHint] = []
    for p in products:
        for warehouse in p.warehouses:
            rows = [a for a in arrivals.get(f"{p.product_id}|{warehouse}", []) if a.unreliable]
            if not rows:
                continue
            by_order: dict[str, list] = {}
            for a in rows:
                entry = by_order.setdefault(
                    a.transport_order or "?",
                    [a.delivery_date, a.days_overdue, _status_label(a), 0.0],
                )
                entry[3] += a.unlocked
            shipments = tuple((no, *vals) for no, vals in by_order.items())
            out.append(
                ReleaseHint(
                    HINT_EXPECTED, p.product_id, p.sku, warehouse,
                    locked=0.0,
                    suggested_release=0.0,
                    sales_rank=(ranks or {}).get(p.product_id),
                    shipments=shipments,
                )
            )
    return out


def _status_label(arrival) -> str:
    # The portal spells it "Receiveing".
    if arrival.status_code == 25 or "receiv" in arrival.status.lower():
        return "Receiving"
    return arrival.status or "?"


def merge_delisted(hints: Sequence[ReleaseHint]) -> list[ReleaseHint]:
    """One suspected-delisted hint per product, not one per region: delisting
    is about the product, so its regions' locks are summed (and listed)."""
    out: list[ReleaseHint] = []
    merged: dict[str, ReleaseHint] = {}
    for h in hints:
        if h.kind != HINT_DELISTED:
            out.append(h)
            continue
        prev = merged.get(h.product_id)
        if prev is None:
            merged[h.product_id] = replace(h, by_region=((h.region, h.locked),))
            continue
        merged[h.product_id] = replace(
            prev,
            region=f"{prev.region}+{h.region}",
            locked=prev.locked + h.locked,
            suggested_release=prev.suggested_release + h.suggested_release,
            by_region=prev.by_region + ((h.region, h.locked),),
        )
    return out + list(merged.values())


def release_hints(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    expected_arrivals: Optional[dict] = None,
    uncommitted_wholesale: Optional[dict[str, float]] = None,
    rule: Optional[ReleaseRule] = None,
) -> list[ReleaseHint]:
    """Production-order and suspected-delisted hints, best seller first.

    `products` must be in sales-rank order, as for `engine.run` — the ranks
    and arrivals decide what R4 ships out, which R3 nets."""
    rule = rule or ReleaseRule()
    context = RuleContext(
        warehouses=list(warehouses),
        ranks={p.product_id: i for i, p in enumerate(products, start=1)},
        expected_arrivals=expected_arrivals or {},
        uncommitted_wholesale=uncommitted_wholesale,
    )
    hints = [h for p in products for a in rule.assess(p, context) for h in a.hints]
    hints = merge_delisted(hints)
    hints += data_hints(products, context.ranks)
    hints.sort(key=lambda h: (h.kind, h.sales_rank or 0, h.region))
    return hints
