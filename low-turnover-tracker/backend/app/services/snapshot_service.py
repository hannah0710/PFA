"""Snapshot CRUD and diff calculations."""

from datetime import date
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.models import Product, StockSnapshot


async def get_latest_snapshot(
    session: AsyncSession, product_id: int
) -> Optional[StockSnapshot]:
    stmt = (
        select(StockSnapshot)
        .where(StockSnapshot.product_id == product_id)
        .order_by(StockSnapshot.snapshot_date.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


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
