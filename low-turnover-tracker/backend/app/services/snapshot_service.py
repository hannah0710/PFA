"""Snapshot CRUD and diff calculations."""

from datetime import date, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import XLSX_PATH
from app.models import ImportLog, Product, StockSnapshot
from app.services import warehouse_api
from app.services.xlsx_parser import get_tracked_skus


async def compute_diff(
    session: AsyncSession, product_id: int, snap_date: date
) -> Optional[dict]:
    """Compute stock change between the given date and the previous snapshot."""
    stmt = (
        select(StockSnapshot)
        .where(
            StockSnapshot.product_id == product_id,
            StockSnapshot.snapshot_date <= snap_date,
        )
        .order_by(StockSnapshot.snapshot_date.desc())
        .limit(2)
    )
    result = await session.execute(stmt)
    snapshots = result.scalars().all()

    if len(snapshots) < 2:
        return None

    current, previous = snapshots[0], snapshots[1]

    def _diff(cur, prev):
        if cur is None or prev is None:
            return None
        return cur - prev

    return {
        "us_stock_change": _diff(current.us_stock, previous.us_stock),
        "us_value_change": _diff(current.us_stock_value, previous.us_stock_value),
        "china_stock_change": _diff(current.china_stock, previous.china_stock),
        "china_value_change": _diff(current.china_stock_value, previous.china_stock_value),
    }


def _sum_ints(*values: Optional[int]) -> Optional[int]:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _parse_api_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


async def import_from_warehouse_api(
    session: AsyncSession, sku_list: Optional[list[str]] = None
) -> dict:
    """Fetch latest stock from the warehouse API and record today's snapshot.

    The SKU roster to query always comes from the source xlsx (see
    xlsx_parser.get_tracked_skus), never from the DB — that xlsx is the
    canonical list of tracked SKUs, and the only place new SKUs get added.
    A SKU the API returns that isn't in the DB yet is auto-created here.

    Only "warehouse_api"-sourced snapshots represent real stock levels (the
    xlsx's stock quantities came from an unreliable manual count and were
    never written as a snapshot in the first place — see
    IMPLEMENTATION_PLAN.md "Baseline correction"). This function only ever
    inserts or updates rows with source="warehouse_api", keyed by (product,
    today's date), so calling it more than once on the same day updates that
    day's snapshot in place rather than creating a duplicate.

    Cost fields (landing cost, FOB cost) are never touched here — the API
    deliberately excludes cost, so every snapshot just copies the current
    cost from Product.us_landing_cost / china_fob_cost (maintained by this
    tracker, ultimately sourced from the xlsx).
    """
    sku_is_brooklyn: dict[str, bool] = {}
    if sku_list is None:
        sku_is_brooklyn = get_tracked_skus(XLSX_PATH)
        sku_list = list(sku_is_brooklyn.keys())

    items = await warehouse_api.fetch_stock_data(sku_list)

    today = date.today()
    products_created = 0
    products_imported = 0
    skus_not_found: list[str] = []

    for item in items:
        sku = item["sku"]
        if item.get("skuNotExist"):
            skus_not_found.append(sku)
            continue

        result = await session.execute(select(Product).where(Product.sku == sku))
        product = result.scalars().first()
        if product is None:
            product = Product(sku=sku, is_brooklyn=sku_is_brooklyn.get(sku, False))
            session.add(product)
            await session.flush()  # assign product.id
            products_created += 1

        us = item.get("usStock", {})
        origin = item.get("originStock", {})
        ethel_cur = us.get("ethelCurrentStock")
        heller_cur = us.get("hellerCurrentStock")
        vernon_cur = us.get("vernonCurrentStock")
        pending = origin.get("pendingTransferStock")
        in_production = origin.get("inProductionStock")

        us_stock = _sum_ints(ethel_cur, heller_cur, vernon_cur)
        china_stock = _sum_ints(pending, in_production)

        us_cost = product.us_landing_cost
        cn_cost = product.china_fob_cost

        today_result = await session.execute(
            select(StockSnapshot).where(
                StockSnapshot.product_id == product.id,
                StockSnapshot.snapshot_date == today,
                StockSnapshot.source == "warehouse_api",
            )
        )
        snapshot = today_result.scalars().first()
        if snapshot is None:
            snapshot = StockSnapshot(product_id=product.id, snapshot_date=today)
            session.add(snapshot)

        snapshot.source = "warehouse_api"
        snapshot.us_stock = us_stock
        snapshot.us_landing_cost = us_cost
        snapshot.us_stock_value = (
            us_stock * us_cost if us_stock is not None and us_cost is not None else None
        )
        snapshot.china_stock = china_stock
        snapshot.china_fob_cost = cn_cost
        snapshot.china_stock_value = (
            china_stock * cn_cost if china_stock is not None and cn_cost is not None else None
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
