"""Orchestrates a warehouse refresh: pull stock + cost, update Product cost
(master data), write one StockSnapshot per SKU for today.

Only source='warehouse_api' snapshots represent real stock. The xlsx's stock
columns are never used. Cost lives on Product: us_landing_cost = cost API
msLandingCost, china_fob_cost = cost API originFobCost.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import XLSX_PATH
from app.models import ImportLog, Product, StockSnapshot
from app.services import warehouse_api
from app.services.xlsx_parser import get_tracked_skus


def _sum_ints(*values: Optional[int]) -> Optional[int]:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_api_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _cost_by_sku(cost_items: list[dict]) -> dict[str, tuple[Optional[float], Optional[float]]]:
    """{sku: (msLandingCost, originFobCost)} for SKUs the cost API knows."""
    out: dict[str, tuple[Optional[float], Optional[float]]] = {}
    for item in cost_items:
        if item.get("skuNotExist"):
            continue
        c = item.get("cost") or {}
        out[item["sku"]] = (_num(c.get("msLandingCost")), _num(c.get("originFobCost")))
    return out


async def import_from_warehouse_api(
    session: AsyncSession, sku_list: Optional[list[str]] = None
) -> dict:
    if sku_list is None:
        sku_list = get_tracked_skus(XLSX_PATH)

    stock_items = await warehouse_api.fetch_stock_data(sku_list)
    cost_items = await warehouse_api.fetch_cost_data(sku_list)
    cost_map = _cost_by_sku(cost_items)

    today = date.today()
    products_created = 0
    products_imported = 0
    skus_not_found: list[str] = []

    for item in stock_items:
        sku = item["sku"]
        if item.get("skuNotExist"):
            skus_not_found.append(sku)
            continue

        product = (
            await session.execute(select(Product).where(Product.sku == sku))
        ).scalars().first()
        if product is None:
            product = Product(sku=sku)
            session.add(product)
            await session.flush()
            products_created += 1

        # Refresh cost master data from the cost API (only if it knows the SKU).
        if sku in cost_map:
            ms_cost, origin_cost = cost_map[sku]
            if ms_cost is not None:
                product.us_landing_cost = ms_cost
            if origin_cost is not None:
                product.china_fob_cost = origin_cost

        us = item.get("usStock", {}) or {}
        origin = item.get("originStock", {}) or {}
        ethel_cur = us.get("ethelCurrentStock")
        heller_cur = us.get("hellerCurrentStock")
        vernon_cur = us.get("vernonCurrentStock")
        pending = origin.get("pendingTransferStock")
        in_production = origin.get("inProductionStock")

        us_stock = _sum_ints(ethel_cur, heller_cur, vernon_cur)
        china_stock = _sum_ints(pending, in_production)
        us_cost = product.us_landing_cost
        cn_cost = product.china_fob_cost

        snapshot = (
            await session.execute(
                select(StockSnapshot).where(
                    StockSnapshot.product_id == product.id,
                    StockSnapshot.snapshot_date == today,
                    StockSnapshot.source == "warehouse_api",
                )
            )
        ).scalars().first()
        if snapshot is None:
            snapshot = StockSnapshot(product_id=product.id, snapshot_date=today)
            session.add(snapshot)

        snapshot.source = "warehouse_api"
        snapshot.us_stock = us_stock
        snapshot.us_landing_cost = us_cost
        snapshot.us_stock_value = (
            round(us_stock * us_cost, 2)
            if us_stock is not None and us_cost is not None
            else None
        )
        snapshot.china_stock = china_stock
        snapshot.china_fob_cost = cn_cost
        snapshot.china_stock_value = (
            round(china_stock * cn_cost, 2)
            if china_stock is not None and cn_cost is not None
            else None
        )
        snapshot.ethel_current_stock = ethel_cur
        snapshot.heller_current_stock = heller_cur
        snapshot.vernon_current_stock = vernon_cur
        snapshot.ethel_expected_stock = us.get("ethelExpectedStock")
        snapshot.heller_expected_stock = us.get("hellerExpectedStock")
        snapshot.vernon_expected_stock = us.get("vernonExpectedStock")
        snapshot.pending_transfer_stock = pending
        snapshot.in_production_stock = in_production
        snapshot.api_last_updated = _parse_api_datetime(item.get("lastUpdated"))

        products_imported += 1

    status = "success" if not skus_not_found else "partial_success"
    session.add(
        ImportLog(
            source="warehouse_api",
            snapshot_date=today,
            products_imported=products_imported,
            status=status,
        )
    )
    await session.commit()

    return {
        "status": status,
        "snapshot_date": today,
        "products_imported": products_imported,
        "products_created": products_created,
        "skus_not_found": skus_not_found,
    }
