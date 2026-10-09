"""Product master data the restock report doesn't carry — origin, brand.

Read from biz.pfa.com/product/manage (`/Products/ProductPaged`). A restock row
carries `wholesaleProductId`, which is the master row's `id`; the SKU number is
the fallback when that doesn't match.
"""

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from pfa_tools.tools.restock.models import ProductRow


@dataclass(frozen=True)
class ProductInfo:
    id: str
    number: str
    origin: str = ""
    brand: str = ""
    #: Unit price per piece, as the product/manage page shows it.
    unit_price: float = 0.0


#: The master fields this tool reads. The full rows carry 100+ fields each —
#: ~110 MB for ~4,000 products — so only these are saved to raw/products.json.
KEPT_FIELDS = (
    "id",
    "number",
    "originName",
    "brandName",
    "price",
    "categoryEnglishName",
    "enabled",
    "isActive",
    # Case pack (pieces) — for codes in an external request that the report
    # doesn't carry (no e-commerce row), so they can still be sized in cases.
    "saleCaseRate",
    "name",
)


def slim(rows: Iterable[dict]) -> list[dict]:
    return [{k: row.get(k) for k in KEPT_FIELDS} for row in rows]


def item_code(sku: str, wholesale_number: str = "") -> str:
    """The 货号 people use: the wholesale (ERP) number when the master has it.

    Otherwise derived from the retail SKU, following how the two relate on the
    2026-10-08 pull: a trailing single-letter variant drops (24053-A → 24053,
    24050-12-A → 24050-12), a bundle keeps its first segment
    (60393-4-COLOR_MIXING → 60393), and a flavour or pick name is cut off
    (88873-MARBELLA → 88873, OL60350-1-ISLANDCOCONUL → OL60350-1,
    84149-RANDOM → 84149).
    """
    if wholesale_number:
        return wholesale_number
    from pfa_tools.tools.restock.units import bundle_size

    if bundle_size(sku) > 1:
        return sku.split("-", 1)[0]
    head, *rest = re.sub(r"-[A-Z]$", "", sku).split("-")
    # Keep numeric segments (24050-12, OL60350-1); stop at the first one
    # naming a flavour or pick (88873-MARBELLA, 84149-RANDOM, 69300-4MIX).
    kept = []
    for part in rest:
        if re.search(r"[A-Za-z]", part):
            break
        kept.append(part)
    return "-".join([head, *kept])


def display_code(sku: str, codes: Optional[dict] = None) -> str:
    """Any SKU label as shown to people: retail SKUs become 货号, a merged
    "A + B" maps each side, and a flavour-family label keeps its wording."""
    codes = codes or {}
    if "（" in sku:  # flavour family "88873（4 口味，按 B_Y 计）" → just the 货号
        return display_code(sku.split("（", 1)[0], codes)
    if " + " in sku:
        return " + ".join(display_code(part.strip(), codes) for part in sku.split(" + "))
    return codes.get(sku) or item_code(sku)


def parse_products(rows: Iterable[dict]) -> list[ProductInfo]:
    return [
        ProductInfo(
            id=str(row.get("id") or ""),
            number=str(row.get("number") or ""),
            origin=str(row.get("originName") or "").strip(),
            brand=str(row.get("brandName") or "").strip(),
            unit_price=float(row.get("price") or 0),
        )
        for row in rows
    ]


def attach(products: Iterable[ProductRow], master: Iterable[ProductInfo]) -> tuple[int, int]:
    """Set `origin`/`brand` on each product from the master.

    Returns (matched by id, matched by number), so a caller can say how well
    the join held up.
    """
    by_id = {p.id: p for p in master if p.id}
    by_number: dict[str, ProductInfo] = {}
    for p in by_id.values():
        by_number.setdefault(p.number, p)

    by_id_hits = by_number_hits = 0
    for product in products:
        info: Optional[ProductInfo] = by_id.get(product.wholesale_product_id)
        if info is not None:
            by_id_hits += 1
        else:
            info = by_number.get(product.sku)
            if info is not None:
                by_number_hits += 1
        if info is not None:
            product.origin = info.origin
            product.brand = info.brand
            product.wholesale_number = info.number
            product.unit_price = info.unit_price
    return by_id_hits, by_number_hits
