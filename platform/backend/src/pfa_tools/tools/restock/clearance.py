"""Item + region pairs set to clearance in the portal get no suggestions.

The report lists, per product, the warehouses where retail is set to clearance
("retailSoldouts"; the portal's "Set to clearance" menu). E-commerce there is
selling the item off, so the tool neither locks nor transfers more into that
region, nor raises releases or attention items for it. External requests for
such a pair are kept — a person asked for them — but noted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

from pfa_tools.core.i18n import tr
from .models import Decision, ProductRow
from .rules.priority import decision_region

#: Region → the warehouses whose clearance flag counts for it (same grouping
#: as the lock regions in pipeline.build_rules).
REGION_WAREHOUSES = {"NJ": ("NJ(Heller)", "NJ(Ethel)"), "CA": ("CA",)}
_REGION_OF = {w: r for r, whs in REGION_WAREHOUSES.items() for w in whs}
NOTE = "该仓已设清仓"
NOTE_EN = "clearance set for this warehouse"
SOURCE_SYSTEM = "系统"


def regions(soldout: Iterable[str]) -> set[str]:
    names = set(soldout)
    return {r for r, whs in REGION_WAREHOUSES.items() if names & set(whs)}


@dataclass
class Clearance:
    #: Retail SKU → clearance regions (each SKU's own flag, before same-product merge).
    by_sku: dict[str, set[str]] = field(default_factory=dict)
    #: Product id → clearance regions (merged rows: only where every member is).
    by_product: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def of(cls, skus: Iterable[ProductRow], products: Iterable[ProductRow]) -> "Clearance":
        return cls(
            by_sku={p.sku: r for p in skus if (r := regions(p.soldout_warehouses))},
            by_product={p.product_id: r for p in products if (r := regions(p.soldout_warehouses))},
        )

    def pairs(self) -> int:
        return sum(len(r) for r in self.by_sku.values())

    def covers(self, product_id: str, region: str, sku: str = "") -> bool:
        if sku in self.by_sku:
            return region in self.by_sku[sku]
        return region in self.by_product.get(product_id, ())

    def covers_decision(self, d: Decision) -> bool:
        region = decision_region(d)
        return self.covers(d.product_id, _REGION_OF.get(region, region), d.sku)

    def drop(self, decisions: Sequence[Decision]) -> tuple[list[Decision], int]:
        """System decisions for clearance pairs removed; external ones noted."""
        out, dropped = [], 0
        for d in decisions:
            if not self.covers_decision(d):
                out.append(d)
            elif d.source == SOURCE_SYSTEM:
                dropped += 1
            else:
                note = tr(NOTE, NOTE_EN)
                out.append(d if note in d.note else d.model_copy(update={"note": tr("；", "; ").join(x for x in (d.note, note) if x)}))
        return out, dropped

    def keep(self, items: Iterable) -> list:
        """Priorities / hints / listing alerts (anything with product_id + region)."""
        return [x for x in items if not self.covers(x.product_id, x.region)]
