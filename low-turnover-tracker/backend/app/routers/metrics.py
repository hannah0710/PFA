from datetime import timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.models import ImportLog, Product, StockSnapshot
from app.schemas import SummaryOut, TrendPoint, GoalProgress

router = APIRouter(prefix="/api/metrics", tags=["metrics"])

SEGMENT_TARGETS = {
    "brooklyn": {"target_value": 500_000, "deadline": "2026-12-31"},
    "united_scents": {"target_value": 1_000_000, "deadline": "2026-12-31"},
}


# The xlsx's stock quantities came from an unreliable manual count and were
# never written as a snapshot (see IMPLEMENTATION_PLAN.md "Baseline
# correction") — only "warehouse_api" snapshots represent real stock levels,
# so every metrics query is scoped to that source.
_REAL_STOCK_SOURCE = "warehouse_api"


def _apply_segment_filter(stmt, segment: str):
    """Join with Product and filter by segment if brooklyn."""
    stmt = stmt.join(Product, StockSnapshot.product_id == Product.id)
    if segment == "brooklyn":
        stmt = stmt.where(Product.is_brooklyn == True)
    return stmt


async def _get_last_refreshed_at(session: AsyncSession):
    """Timestamp of the most recent warehouse API import, for display on the dashboard."""
    stmt = select(func.max(ImportLog.import_date)).where(ImportLog.source == _REAL_STOCK_SOURCE)
    result = await session.execute(stmt)
    last_refreshed_at = result.scalar()
    # SQLite doesn't preserve tzinfo across storage, but ImportLog.import_date
    # is always written as UTC (see models.py) — reattach it so the API
    # response is unambiguous for clients.
    if last_refreshed_at is not None and last_refreshed_at.tzinfo is None:
        last_refreshed_at = last_refreshed_at.replace(tzinfo=timezone.utc)
    return last_refreshed_at


@router.get("/summary", response_model=SummaryOut)
async def get_summary(
    segment: str = Query("united_scents"),
    session: AsyncSession = Depends(get_session),
):
    # Get the latest snapshot date
    date_stmt = select(func.max(StockSnapshot.snapshot_date)).where(
        StockSnapshot.source == _REAL_STOCK_SOURCE
    )
    date_result = await session.execute(date_stmt)
    latest_date = date_result.scalar()

    if latest_date is None:
        return SummaryOut(
            total_skus=0, brooklyn_skus=0,
            total_us_stock=0, total_us_value=0.0,
            total_china_stock=0, total_china_value=0.0,
            total_stock=0, total_value=0.0,
            last_refreshed_at=await _get_last_refreshed_at(session),
        )

    # Count products based on segment
    if segment == "brooklyn":
        total_stmt = select(func.count()).select_from(Product).where(Product.is_brooklyn == True)
    else:
        total_stmt = select(func.count()).select_from(Product)
    total_result = await session.execute(total_stmt)
    total_skus = total_result.scalar()

    bk_stmt = select(func.count()).select_from(Product).where(Product.is_brooklyn == True)
    bk_result = await session.execute(bk_stmt)
    brooklyn_skus = bk_result.scalar()

    # Aggregate latest snapshots with segment filter
    agg_stmt = select(
        func.coalesce(func.sum(StockSnapshot.us_stock), 0),
        func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0),
        func.coalesce(func.sum(StockSnapshot.china_stock), 0),
        func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
    ).where(
        StockSnapshot.snapshot_date == latest_date,
        StockSnapshot.source == _REAL_STOCK_SOURCE,
    )
    agg_stmt = _apply_segment_filter(agg_stmt, segment)
    agg_result = await session.execute(agg_stmt)
    row = agg_result.one()

    us_stock, us_value, cn_stock, cn_value = int(row[0]), float(row[1]), int(row[2]), float(row[3])

    return SummaryOut(
        total_skus=total_skus,
        brooklyn_skus=brooklyn_skus,
        total_us_stock=us_stock,
        total_us_value=us_value,
        total_china_stock=cn_stock,
        total_china_value=cn_value,
        total_stock=us_stock + cn_stock,
        total_value=us_value + cn_value,
        last_refreshed_at=await _get_last_refreshed_at(session),
    )


@router.get("/trends", response_model=list[TrendPoint])
async def get_trends(
    segment: str = Query("united_scents"),
    session: AsyncSession = Depends(get_session),
):
    stmt = (
        select(
            StockSnapshot.snapshot_date,
            func.coalesce(func.sum(StockSnapshot.us_stock), 0),
            func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0),
            func.coalesce(func.sum(StockSnapshot.china_stock), 0),
            func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
        )
        .where(StockSnapshot.source == _REAL_STOCK_SOURCE)
        .group_by(StockSnapshot.snapshot_date)
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    stmt = _apply_segment_filter(stmt, segment)
    result = await session.execute(stmt)
    return [
        TrendPoint(
            snapshot_date=row[0],
            total_us_stock=int(row[1]),
            total_us_value=float(row[2]),
            total_china_stock=int(row[3]),
            total_china_value=float(row[4]),
        )
        for row in result.all()
    ]


@router.get("/goal-progress", response_model=GoalProgress)
async def get_goal_progress(
    segment: str = Query("united_scents"),
    session: AsyncSession = Depends(get_session),
):
    # Get first and latest snapshot dates
    dates_stmt = select(
        func.min(StockSnapshot.snapshot_date),
        func.max(StockSnapshot.snapshot_date),
    ).where(StockSnapshot.source == _REAL_STOCK_SOURCE)
    dates_result = await session.execute(dates_stmt)
    first_date, latest_date = dates_result.one()

    target_info = SEGMENT_TARGETS.get(segment, SEGMENT_TARGETS["united_scents"])
    target_value = target_info["target_value"]
    deadline = target_info["deadline"]

    if first_date is None:
        return GoalProgress(
            initial_value=0.0, current_value=0.0,
            target_value=target_value, deadline=deadline,
            value_reduction_pct=0.0,
        )

    async def _total_value(snap_date):
        stmt = select(
            func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0)
            + func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
        ).where(
            StockSnapshot.snapshot_date == snap_date,
            StockSnapshot.source == _REAL_STOCK_SOURCE,
        )
        stmt = _apply_segment_filter(stmt, segment)
        result = await session.execute(stmt)
        row = result.one()
        return float(row[0])

    initial_value = await _total_value(first_date)
    current_value = await _total_value(latest_date)

    needed = initial_value - target_value
    achieved = initial_value - current_value
    pct = (achieved / needed * 100) if needed > 0 else 100.0

    return GoalProgress(
        initial_value=round(initial_value, 2),
        current_value=round(current_value, 2),
        target_value=target_value,
        deadline=deadline,
        value_reduction_pct=round(pct, 2),
    )
