"""Bundles and flavour families: sizing in the units stock actually moves in.

Every number on the restock report is per report "piece". Two kinds of SKU
mean something else by it:

* **Bundles** — `60393-4-COLOR_MIXING`, `89984-6COLOR_MIX`: one piece is a
  bundle of N singles, and stock moves as singles. So every quantity (sales and
  stock) is multiplied by N before the rules run; what they size comes out in
  singles, and case packs apply to singles.

* **Flavour families** — `60396-SWEET_GUAVA`, `60396-BLACK_PLUM`, …: SKUs that
  share one wholesale product. Each flavour has its own e-commerce stock, but
  the wholesale and locked pools are the base product's (60396), and a case of
  it holds every flavour in fixed equal parts. So a flavour short N pieces needs
  N × k / case-pack cases (k = number of flavours), and the family needs the
  largest of those. Each flavour is turned into a "whole family seen through
  this flavour" — its demand and e-commerce stock × k, the shared pools as
  they are — so a rule's gap on it is k × that flavour's own gap. After the
  rules run, `collapse` keeps, per family, region and action, the flavour
  that needs the most (for a release: the least, and only if every flavour
  can spare it), relabelled as the base product.

`k` is the number of report SKUs sharing the wholesale product. A flavour with
no sales in the window isn't on the report, so k can undercount.

Both transforms are 1:1 and keep `product_id`, so ranks, arrivals and order
lookups line up with the displayed rows; reports show the untransformed ones.
"""

import re
from dataclasses import dataclass, field, replace
from typing import Optional, Sequence

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.models import Decision, ProductRow

_BUNDLE = re.compile(r"-(\d+)-?COLOR_MIX", re.IGNORECASE)

#: Per-warehouse fields that belong to the shared wholesale product of a
#: flavour family — left as they are. Everything else per warehouse (the
#: e-commerce side) is the flavour's own and gets scaled.
_SHARED_FIELDS = {
    "wholesale_locked_local",
    "wholesale_locked_local_pending",
    "wholesale_locked_transfer",
    "wholesale_locked_transfer_pending",
    "wholesale_locked_expected",
    "wholesale_locked_expected_pending",
    "wholesale_saleable",
    "wholesale_expected",
    "wholesale_expected_overlocked",
    "wholesale_expected_unreliable",
    "outbounding",
    "abnormal",
}

_SALES_FIELDS = (
    "qty_wait_confirm",
    "sales_today",
    "sales_past_1d",
    "sales_past_2d",
    "sales_past_7d",
    "sales_past_30d",
    "avg_daily_7d",
    "avg_daily_30d",
)

_VELOCITY_FIELDS = ("demand_daily", "last_day", "recent", "last_day_norm", "recent_norm")


def bundle_size(sku: str) -> int:
    """N for an N-COLOR_MIX bundle, else 1."""
    m = _BUNDLE.search(sku)
    return int(m.group(1)) if m else 1


def region_daily_7d(product: ProductRow, share: float) -> float:
    """A region's share of the last 7 days' sales, per day, in the pieces the
    report sells — a bundle counts once, not as its N singles. (A flavour as
    the rules see it stands for its whole family, so a family is judged on
    the family's sales.)"""
    return share * product.sales_past_7d / 7 / bundle_size(product.sku)


@dataclass
class Family:
    """Flavours sharing one wholesale product."""

    wholesale_product_id: str
    base: str
    members: list[ProductRow] = field(default_factory=list)

    @property
    def k(self) -> int:
        return len(self.members)

    def label(self, flavour_sku: str) -> str:
        flavour = flavour_sku[len(self.base):].lstrip("-") or flavour_sku
        return f"{self.base}（{self.k} 口味，按 {flavour} 计）"


def families(products: Sequence[ProductRow]) -> dict[str, Family]:
    """{product_id: its Family} for every flavour in a family of 2+."""
    groups: dict[str, list[ProductRow]] = {}
    for p in products:
        if p.wholesale_product_id and bundle_size(p.sku) == 1:
            groups.setdefault(p.wholesale_product_id, []).append(p)
    out: dict[str, Family] = {}
    for wid, members in groups.items():
        if len(members) < 2:
            continue
        family = Family(wid, _common_base([m.sku for m in members]), list(members))
        for m in members:
            out[m.product_id] = family
    return out


def _common_base(skus: Sequence[str]) -> str:
    """'60396' from 60396-SWEET_GUAVA, 60396-BLACK_PLUM, …"""
    first = skus[0].split("-")
    n = 0
    while n < len(first) and all(len(s.split("-")) > n and s.split("-")[n] == first[n] for s in skus):
        n += 1
    return "-".join(first[:n]) or skus[0]


def _scaled(product: ProductRow, factor: float, shared: set[str]) -> ProductRow:
    warehouses = {}
    for name, stock in product.warehouses.items():
        updates = {
            f: getattr(stock, f) * factor
            for f, info in type(stock).model_fields.items()
            if info.annotation is float and f not in shared
        }
        warehouses[name] = stock.model_copy(update=updates)
    velocity = (
        product.velocity.model_copy(
            update={f: getattr(product.velocity, f) * factor for f in _VELOCITY_FIELDS}
        )
        if product.velocity
        else None
    )
    return product.model_copy(
        update={
            "warehouses": warehouses,
            "velocity": velocity,
            **{f: getattr(product, f) * factor for f in _SALES_FIELDS},
        }
    )


def for_rules(
    products: Sequence[ProductRow], everything: Optional[Sequence[ProductRow]] = None
) -> tuple[list[ProductRow], dict[str, Family]]:
    """The products the rules run on, in the same order, plus the families.

    Families are found across `everything` pulled (default: `products`), so a
    --top cut can't drop a flavour from k."""
    fams = families(everything if everything is not None else products)
    out = []
    for p in products:
        n = bundle_size(p.sku)
        if n > 1:
            out.append(_scaled(p, n, shared=set()))
        elif p.product_id in fams:
            out.append(_scaled(p, fams[p.product_id].k, shared=_SHARED_FIELDS))
        else:
            out.append(p)
    return out, fams


# --- back to one recommendation per family ----------------------------------

RELEASE_ACTIONS = {"RELEASE_LOCK"}


def collapse(decisions: Sequence[Decision], fams: dict[str, Family]) -> list[Decision]:
    """Per family, region and action, keep the binding flavour's decisions,
    relabelled as the base product. Bundles get a note on the unit."""
    out: list[Decision] = []
    grouped: dict[tuple[str, str, str], dict[str, list[Decision]]] = {}
    for d in decisions:
        family = fams.get(d.product_id)
        if family is None:
            n = bundle_size(d.sku)
            if n > 1:
                d = d.model_copy(update={"reason": d.reason + tr(f" [组合装 ×{n}，数量按单件]", f" [bundle ×{n}, quantity in singles]")})
            out.append(d)
            continue
        key = (family.wholesale_product_id, d.action, d.to_warehouse or "")
        grouped.setdefault(key, {}).setdefault(d.product_id, []).append(d)

    for (wid, action, _), by_flavour in grouped.items():
        family = next(f for f in fams.values() if f.wholesale_product_id == wid)
        totals = {pid: sum(x.quantity or 0 for x in rows) for pid, rows in by_flavour.items()}
        if action in RELEASE_ACTIONS:
            # Release only what every flavour can spare.
            if len(by_flavour) < family.k:
                continue
            binding = min(totals, key=lambda pid: (totals[pid], pid))
        else:
            binding = max(totals, key=lambda pid: (totals[pid], pid))
        flavour = next(m for m in family.members if m.product_id == binding)
        for d in by_flavour[binding]:
            out.append(
                d.model_copy(
                    update={
                        "sku": family.label(flavour.sku),
                        "reason": d.reason + tr(f" [口味款：{family.k} 口味共用 {family.base}，按 {flavour.sku} 计]",
                                                f" [flavours: {family.k} flavours share {family.base}, counted as {flavour.sku}]"),
                    }
                )
            )
    return out


def family_key(product_id: str, fams: dict[str, Family]) -> Optional[str]:
    family = fams.get(product_id)
    return family.wholesale_product_id if family else None


def scale_arrivals(arrivals: dict, products: Sequence[ProductRow]) -> dict:
    """Bundle shipments in singles, to match the bundle's scaled stock. A
    flavour's shipments are the shared base product's — left as they are."""
    factors = {p.product_id: bundle_size(p.sku) for p in products if bundle_size(p.sku) > 1}
    if not factors:
        return arrivals
    out = dict(arrivals)
    for key, rows in arrivals.items():
        n = factors.get(key.split("|", 1)[0])
        if n:
            out[key] = [
                replace(a, quantity=a.quantity * n, quantity_locked=a.quantity_locked * n)
                for a in rows
            ]
    return out


def scale_totals(totals: Optional[dict[str, float]], products: Sequence[ProductRow]) -> Optional[dict[str, float]]:
    """`pid|region` quantities (e.g. waiting orders) for bundles, in singles."""
    if totals is None:
        return None
    factors = {p.product_id: bundle_size(p.sku) for p in products}
    return {k: v * factors.get(k.split("|", 1)[0], 1) for k, v in totals.items()}


def dedupe_priorities(priorities, fams: dict[str, Family]):
    """One region picture per family: the most urgent flavour's, labelled as
    the base product."""
    from pfa_tools.tools.restock.rules.priority import RANK

    out, best = [], {}
    for rp in priorities:
        family = fams.get(rp.product_id)
        if family is None:
            out.append(rp)
            continue
        key = (family.wholesale_product_id, rp.region)
        gap = (rp.lock_assessment.gap if rp.lock_assessment else 0) + (
            rp.transfer_assessment.shortfall if rp.transfer_assessment else 0
        )
        score = (RANK[rp.combined], -gap)
        if key not in best or score < best[key][0]:
            flavour = next(m for m in family.members if m.product_id == rp.product_id)
            best[key] = (score, replace(rp, sku=family.label(flavour.sku)))
    return out + [rp for _, rp in best.values()]


def dedupe_hints(hints, fams: dict[str, Family]):
    """One hint per family, kind and region — the flavours share the pools the
    hint is about."""
    out, seen = [], set()
    for h in hints:
        family = fams.get(h.product_id)
        if family is None:
            out.append(h)
            continue
        key = (family.wholesale_product_id, h.kind, h.region)
        if key in seen:
            continue
        seen.add(key)
        out.append(replace(h, sku=f"{family.base}（{family.k} 口味）"))
    return out
