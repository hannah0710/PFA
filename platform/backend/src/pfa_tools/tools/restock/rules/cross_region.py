"""Playbook rule 4 — cross-region transfer (美东调美西 / 美西调美东).

When one region's e-commerce stock is about to run out and nothing there can be
locked, but the other region is holding far more than it needs, move stock
across. Which way a product may move depends on where it's made — the origin
comes from the product master (products.py), not the restock report:

| Direction | Origin            | Dest short of | Source keeps | Fill dest to |
|-----------|-------------------|---------------|--------------|--------------|
| 美东调美西 | India, Turkey     | 30 days       | 120 days     | 90 days      |
| 美西调美东 | China             | 30 days       | 60 days      | 60 days      |

```
dest e-com     = R2 coverage at the destination (retail + inbound + every lock)
dest lockable  = wholesale saleable + unlocked expected landing within 30 days
source stock   = R2 coverage at the source + wholesale saleable
surplus        = source stock − keep_days × source demand
move           = min(fill_days × dest demand − dest e-com, surplus)
```

Fires only when dest e-com < 30 days, dest lockable < one case, and surplus > 0.
Only the top 200 sellers (by this run's sales rank, jewelry excluded) qualify.

The stock physically moved comes from the source's approved local locks first,
then its wholesale saleable — Ethel before Heller in NJ — after taking out what
R1 moves and R2 locks there this run, so no unit is promised twice. R3
(release) runs after this rule and nets its outflow — a destination running
out comes before handing surplus back to wholesale. Whole cases, rounded down.

Tier: P0 when the destination has under 14 days, else P1.
"""

from dataclasses import dataclass
from typing import Optional, Sequence

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.cases import round_down_to_cases
from pfa_tools.tools.restock.rules.lock_cover import (
    DEFAULT_REGIONS,
    POOL_ON_HAND,
    LockCoverRule,
    LockRegion,
    _coverage,
    _expected_pools,
)
from pfa_tools.tools.restock.rules.retail_cover import RetailCoverRule
from pfa_tools.tools.restock.units import region_daily_7d

ACTION = "CROSS_REGION_TRANSFER"

TOP_N = 200
DEST_SHORT_DAYS = 30
DEST_LOCKABLE_WINDOW_DAYS = 30
P0_DAYS = 14

POOL_LOCKED = "locked-local"
POOL_SALEABLE = "wholesale-saleable"

#: Warehouses in the order stock leaves them — bulk before e-commerce.
SHIP_ORDER = {"NJ": ("NJ(Ethel)", "NJ(Heller)"), "CA": ("CA",)}


@dataclass(frozen=True)
class Lane:
    label: str
    source: str
    dest: str
    #: Lower-cased origin names that may travel this lane; the master's
    #: spelling is matched case-insensitively.
    origins: frozenset
    keep_days: int
    fill_days: int
    #: The destination must have less than this many days of e-com stock.
    dest_short_days: int = DEST_SHORT_DAYS


#: Spellings the product master may use for an origin, beyond its English name.
ORIGIN_ALIASES = {
    "india": {"印度"},
    "turkey": {"türkiye", "turkiye", "土耳其"},
    "china": {"中国", "中国大陆"},
}


def with_aliases(names) -> frozenset:
    names = {n.strip().lower() for n in names if n.strip()}
    return frozenset(names | {a for n in names for a in ORIGIN_ALIASES.get(n, ())})


#: A lane's label in English (the label itself is the Chinese the team uses).
LANE_EN = {"美东调美西": "East → West", "美西调美东": "West → East"}


def lane_name(label: str) -> str:
    """A lane label in the request's language."""
    return tr(label, LANE_EN.get(label, label))


LANES: tuple[Lane, ...] = (
    Lane("美东调美西", "NJ", "CA", frozenset({"india", "印度", "turkey", "türkiye", "turkiye", "土耳其"}), 120, 90),
    Lane("美西调美东", "CA", "NJ", frozenset({"china", "中国", "中国大陆"}), 60, 60),
)


def lane_for(product: ProductRow, lanes: Sequence[Lane] = LANES) -> Optional[Lane]:
    origin = product.origin.strip().lower()
    if not origin:
        return None
    return next((lane for lane in lanes if origin in lane.origins), None)


class CrossRegionRule:
    rule_id = "R4-cross-region"
    priority = 40

    def __init__(
        self,
        regions: Sequence[LockRegion] = DEFAULT_REGIONS,
        top_n: int = TOP_N,
        lanes: Sequence[Lane] = LANES,
        retail_rule: Optional[RetailCoverRule] = None,
        lock_rule: Optional[LockCoverRule] = None,
    ):
        self.regions = {r.name: r for r in regions}
        self.top_n = top_n
        self.lanes = tuple(lanes)
        #: The R1 / R2 this run uses — what they take at the source is netted
        #: out of what can ship, so they must be configured the same way.
        self.retail_rule = retail_rule or RetailCoverRule()
        self.lock_rule = lock_rule or LockCoverRule()

    def evaluate(
        self, product: ProductRow, context: RuleContext
    ) -> Optional[list[Decision]]:
        lane = lane_for(product, self.lanes)
        if lane is None or not product.demand_daily:
            return None
        rank = context.ranks.get(product.product_id)
        if rank is None or rank > self.top_n:
            return None
        source = self.regions.get(lane.source)
        dest = self.regions.get(lane.dest)
        if source is None or dest is None:
            return None
        # Too slow at the destination to move stock across for.
        if region_daily_7d(product, dest.demand_share) < self.lock_rule.min_region_daily:
            return None
        src_whs = [w for w in source.warehouses if w in context.warehouses and w in product.warehouses]
        dst_whs = [w for w in dest.warehouses if w in context.warehouses and w in product.warehouses]
        if not src_whs or not dst_whs:
            return None

        dest_demand = dest.demand_share * product.demand_daily
        source_demand = source.demand_share * product.demand_daily
        dest_ecom = _coverage(product, dst_whs)
        dest_days = dest_ecom / dest_demand
        if dest_days >= lane.dest_short_days:
            return None

        case = product.case_pack if product.case_pack > 0 else 1.0
        dest_lockable = sum(
            product.warehouses[w].wholesale_saleable
            + _expected_pools(product, w, DEST_LOCKABLE_WINDOW_DAYS, context).in_time
            for w in dst_whs
        )
        if dest_lockable >= case:
            return None

        source_stock = _coverage(product, src_whs) + sum(
            product.warehouses[w].wholesale_saleable for w in src_whs
        )
        surplus = source_stock - lane.keep_days * source_demand
        need = lane.fill_days * dest_demand - dest_ecom
        target = min(need, surplus)
        if target <= 0:
            return None

        pools = _movable_pools(
            product, lane.source, src_whs, context, self.retail_rule, self.lock_rule
        )
        target_cases, _ = round_down_to_cases(target, product.case_pack)
        if not target_cases:
            return None

        remaining = target_cases
        allocations: list[tuple[str, str, float, int]] = []
        for warehouse, pool, qty in pools:
            cases, _ = round_down_to_cases(qty, product.case_pack)
            take = min(cases or 0, remaining)
            if take > 0:
                allocations.append((warehouse, pool, qty, take))
                remaining -= take
            if remaining == 0:
                break

        moved = sum(take * product.case_pack for *_, take in allocations)
        shared = {
            "cover_days": round(dest_days, 2),
            "required_days": float(lane.fill_days),
            "daily_demand": round(dest_demand, 2),
            "available": round(dest_ecom, 2),
            "shortfall": round(need, 2),
            "unfilled": round(max(need - moved, 0.0), 2),
        }
        decisions = [
            Decision(
                sku=product.sku,
                product_id=product.product_id,
                action=ACTION,
                quantity=float(take * product.case_pack),
                quantity_cases=take,
                from_warehouse=warehouse,
                to_warehouse=lane.dest,
                source_pool=pool,
                rule_id=self.rule_id,
                priority="P0" if dest_days < P0_DAYS else "P1",
                reason=(
                    f"{lane_name(lane.label)} ({product.origin}): {lane.dest} e-com covers "
                    f"{dest_days:,.1f} days with nothing lockable there; "
                    f"{lane.source} holds {source_stock:,.0f} pcs, "
                    f"{surplus:,.0f} above {lane.keep_days} days — move {take:,} "
                    f"case{'s' if take != 1 else ''} of {pool} from {warehouse} "
                    f"toward {lane.fill_days} days at {lane.dest}"
                ),
                details={**shared, "source_available": qty},
            )
            for warehouse, pool, qty, take in allocations
        ]
        return decisions or None


def _movable_pools(
    product: ProductRow,
    region: str,
    warehouses: Sequence[str],
    context: RuleContext,
    retail_rule: Optional[RetailCoverRule] = None,
    lock_rule: Optional[LockCoverRule] = None,
) -> list[tuple[str, str, float]]:
    """(warehouse, pool, qty) at the source, net of what R1/R2 use this run.

    R3 (release) is *not* netted here: moving stock to where e-commerce is
    running out comes before handing surplus back to wholesale, so R3 nets
    this rule's outflow instead (see release.py)."""
    plain = RuleContext(warehouses=context.warehouses, expected_arrivals=context.expected_arrivals, ranks=context.ranks)

    locked_used: dict[str, float] = {}
    for a in (retail_rule or RetailCoverRule()).assess(product, plain):
        for alloc in a.allocations:
            locked_used[alloc.source] = locked_used.get(alloc.source, 0.0) + alloc.quantity

    saleable_used: dict[str, float] = {}
    for a in (lock_rule or LockCoverRule()).assess(product, plain):
        for alloc in a.allocations:
            if alloc.pool == POOL_ON_HAND:
                saleable_used[alloc.warehouse] = saleable_used.get(alloc.warehouse, 0.0) + alloc.quantity

    order = [w for w in SHIP_ORDER.get(region, tuple(warehouses)) if w in warehouses]
    pools: list[tuple[str, str, float]] = []
    for attr, pool, used in (
        ("wholesale_locked_local", POOL_LOCKED, locked_used),
        ("wholesale_saleable", POOL_SALEABLE, saleable_used),
    ):
        for w in order:
            qty = max(getattr(product.warehouses[w], attr) - used.get(w, 0.0), 0.0)
            if qty > 0:
                pools.append((w, pool, qty))
    return pools
