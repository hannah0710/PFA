"""API rows -> ProductRow.

Two things drive the shape of this module:

1. Per-warehouse stock lives in each row's `sums` array, and that array is the
   only trustworthy source. Some row-level fields look like totals but aren't:
   on SKU RE89212-A, row-level `quantityWholesaleLockedExpected` reads 0 while
   its warehouses sum to 29,544 — and the Excel export agrees with the
   warehouses (`NJ(Ethel): 12,720`, `CA: 16,824`). The grid renders those
   columns from `sums` too. So every total here is computed from the
   warehouses, never read off the row.
2. Warehouse names are discovered from the data, never hardcoded, so a new
   location shows up on its own.
"""

from typing import Any, Iterable, Optional

from pfa_tools.tools.restock.models import ProductRow, WarehouseStock

# API field -> our field, for the per-warehouse entries.
_WAREHOUSE_FIELDS = {
    "quantityAvailable": "retail_saleable",
    "quantityBookingWaitReceive": "retail_wait_receive",
    "quantityTransferWaitReceive": "transfer_wait_receive",
    "quantityOwnOrderLock": "wholesale_locked_local",
    "quantityOwnWaitAuditOrderLock": "wholesale_locked_local_pending",
    "quantityTransferOrderLock": "wholesale_locked_transfer",
    "quantityTransferWaitAuditOrderLock": "wholesale_locked_transfer_pending",
    "quantityWholesaleLockedExpected": "wholesale_locked_expected",
    "quantityWholesaleWaitAuditLockedExpected": "wholesale_locked_expected_pending",
    # Their typo, not ours.
    "quantityWholesaleAvaialble": "wholesale_saleable",
    "quantityWholesaleExpected": "wholesale_expected",
    "quantityOutbounding": "outbounding",
    "quantityAbnormal": "abnormal",
    "quantityOnlineOrderLock": "online_order_lock",
}

#: (approved field, its wait-audit field). The portal's lock figure already
#: includes the wait-audit part: on every pending local lock across 21 days of
#: pulls, `quantityOwnOrderLock` equals the portal's own total lock
#: (`replaceProductStocks[].quantityOrderLock`) with the wait-audit amount inside
#: it — 69300 at NJ(Heller) reads 2,400 locked, 2,400 wait-audit, 2,400 total.
#: Taken at face value, the pending part counts twice (2026-12-04: NJ read 68.9
#: days of lock cover, really 47.3, so no lock was suggested). Washed here so
#: the locked fields are approved-only, as the model documents. Applied to all
#: three kinds: expected follows the same pattern (pending never exceeds it);
#: transfer has never carried a pending lock to check against.
_PENDING_INSIDE = (
    ("wholesale_locked_local", "wholesale_locked_local_pending"),
    ("wholesale_locked_transfer", "wholesale_locked_transfer_pending"),
    ("wholesale_locked_expected", "wholesale_locked_expected_pending"),
)

_TEXT_FIELDS = {
    "product_id",
    "sku",
    "name",
    "name_cn",
    "category",
    "image_path",
    "upc",
    "wholesale_product_id",
    "stockout_date_7d",
    "stockout_date_30d",
}

_ROW_FIELDS = {
    "productId": "product_id",
    "productNumber": "sku",
    "productEnglishName": "name",
    "productName": "name_cn",
    "categoryEnglishName": "category",
    "imagePath": "image_path",
    "caseRate": "case_pack",
    "palletRate": "pallet_rate",
    "layerRate": "layer_rate",
    "caseWeight": "case_weight",
    "caseVolume": "case_volume",
    "upc": "upc",
    "wholesaleProductId": "wholesale_product_id",
    "quantityWaitConfirm": "qty_wait_confirm",
    "quantitySaleToday": "sales_today",
    "quantitySalePast1": "sales_past_1d",
    "quantitySalePast2": "sales_past_2d",
    "quantitySalePast7": "sales_past_7d",
    "quantitySalePast30": "sales_past_30d",
    "quantitySaleAveragePast7": "avg_daily_7d",
    "quantitySaleAveragePast30": "avg_daily_30d",
    "estimatedStockoutDate_Past7": "stockout_date_7d",
    "estimatedStockoutDate_Past30": "stockout_date_30d",
}

#: Row keys consumed elsewhere or deliberately dropped, so they don't clutter
#: `raw`. The stockout *day counts* are excluded on purpose: they carry
#: sentinels for non-sellers (16,817 days). Use ProductRow.days_cover_7d.
_ROW_IGNORED = {
    "sums",
    "retailSoldouts",
    "estimatedStockoutDays_Past7",
    "estimatedStockoutDays_Past30",
}


def _num(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def wash_warehouse(entry: dict, soldout_names: set[str]) -> WarehouseStock:
    name = _text(entry.get("warehouseName"))
    stock = WarehouseStock(
        warehouse_id=_text(entry.get("warehouseId")),
        warehouse_name=name,
        is_soldout=name in soldout_names or bool(entry.get("isRetailSoldout")),
    )
    for api_field, our_field in _WAREHOUSE_FIELDS.items():
        setattr(stock, our_field, _num(entry.get(api_field)))
    for approved, pending in _PENDING_INSIDE:
        setattr(stock, approved, max(getattr(stock, approved) - getattr(stock, pending), 0.0))
    # Negative unlocked expected = locked beyond what's inbound (seen on 60118-A
    # at CA: -312 against 552 locked). Nothing is available there, and a
    # negative would drag "wholesale saleable + expected" under zero — reading
    # 12 cases on hand as "wholesale is out". Treated as 0; the gap is kept.
    if stock.wholesale_expected < 0:
        stock.wholesale_expected_overlocked = -stock.wholesale_expected
        stock.wholesale_expected = 0.0
    return stock


def wash_row(row: dict) -> ProductRow:
    soldout_names = {
        _text(s.get("warehouseName"))
        for s in row.get("retailSoldouts") or []
        if s.get("warehouseName")
    }

    values: dict[str, Any] = {}
    for api_field, our_field in _ROW_FIELDS.items():
        raw_value = row.get(api_field)
        values[our_field] = (
            _text(raw_value) if our_field in _TEXT_FIELDS else _num(raw_value)
        )

    warehouses: dict[str, WarehouseStock] = {}
    for entry in row.get("sums") or []:
        stock = wash_warehouse(entry, soldout_names)
        if stock.warehouse_name:
            warehouses[stock.warehouse_name] = stock

    # A warehouse named in retailSoldouts but absent from sums still has to
    # appear, or "sold out everywhere" would read as "sold out nowhere".
    for name in soldout_names - warehouses.keys():
        warehouses[name] = WarehouseStock(
            warehouse_id="", warehouse_name=name, is_soldout=True
        )

    return ProductRow(
        **values,
        warehouses=warehouses,
        soldout_warehouses=soldout_names,
        raw={
            k: v
            for k, v in row.items()
            if k not in _ROW_FIELDS and k not in _ROW_IGNORED
        },
    )


def wash_rows(rows: Iterable[dict]) -> list[ProductRow]:
    """Wash a pull, flagging any SKU that appears on more than one row."""
    washed = [wash_row(row) for row in rows]

    counts: dict[str, int] = {}
    for product in washed:
        counts[product.sku] = counts.get(product.sku, 0) + 1
    for product in washed:
        if counts[product.sku] > 1:
            product.duplicate_sku = True

    return washed


#: Jewelry is outside this tool's remit entirely — no ranking, no rules.
JEWELRY_CATEGORY = "Jewelry"


def is_jewelry_row(row: dict) -> bool:
    """Raw-API-row version, for filtering before a pull is washed."""
    return _text(row.get("categoryEnglishName")).strip() == JEWELRY_CATEGORY


def exclude_jewelry(products: Iterable[ProductRow]) -> tuple[list[ProductRow], int]:
    """(products without jewelry, how many were dropped)."""
    products = list(products)
    kept = [p for p in products if p.category.strip() != JEWELRY_CATEGORY]
    return kept, len(products) - len(kept)


def warehouse_names(products: Iterable[ProductRow]) -> list[str]:
    """Every warehouse seen in this pull, in first-seen order."""
    names: list[str] = []
    for product in products:
        for name in product.warehouses:
            if name not in names:
                names.append(name)
    return names


def thumbnail_url(image_path: str, size: int = 200) -> Optional[str]:
    """Public CDN URL for a product thumbnail.

    `imagePath` arrives with a size suffix already applied
    (`/images/stores/703/66/4718312317220578356.jpg!2000x2000`); the portal's
    own helper swaps the extension for .webp and re-suffixes. These render
    without authentication.
    """
    if not image_path:
        return None
    path = image_path.split("!", 1)[0]
    filename = path.rsplit("/", 1)[-1]
    stem = path.rsplit(".", 1)[0] if "." in filename else path
    return f"https://res.pfa.com{stem}.webp!{size}x{size}"
