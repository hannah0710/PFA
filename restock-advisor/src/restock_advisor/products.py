"""Product master data the restock report doesn't carry — origin, brand.

Read from biz.pfa.com/product/manage (`/Products/ProductPaged`). A restock row
carries `wholesaleProductId`, which is the master row's `id`; the SKU number is
the fallback when that doesn't match.
"""

from dataclasses import dataclass
from typing import Iterable, Optional

from restock_advisor.models import ProductRow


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
)


def slim(rows: Iterable[dict]) -> list[dict]:
    return [{k: row.get(k) for k in KEPT_FIELDS} for row in rows]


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
            product.unit_price = info.unit_price
    return by_id_hits, by_number_hits
