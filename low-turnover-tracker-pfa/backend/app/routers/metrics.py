from datetime import timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import GOAL_DEADLINE, GOAL_TARGET_VALUE
from app.database import get_session
from app.models import ImportLog, Product, StockSnapshot
from app.schemas import SummaryOut, TrendPoint, GoalProgress

router = APIRouter(prefix="/api/metrics", tags=["metrics"])

_REAL_STOCK_SOURCE = "warehouse_api"


async def _get_last_refreshed_at(session: AsyncSession):
    stmt = select(func.max(ImportLog.import_date)).where(ImportLog.source == _REAL_STOCK_SOURCE)
    last = (await session.execute(stmt)).scalar()
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last


@router.get("/summary", response_model=SummaryOut)
async def get_summary(session: AsyncSession = Depends(get_session)):
    latest_date = (
        await session.execute(
            select(func.max(StockSnapshot.snapshot_date)).where(
                StockSnapshot.source == _REAL_STOCK_SOURCE
            )
        )
    ).scalar()

    total_skus = (await session.execute(select(func.count()).select_from(Product))).scalar()

    if latest_date is None:
        return SummaryOut(
            total_skus=total_skus,
            total_us_stock=0, total_us_value=0.0,
            total_china_stock=0, total_china_value=0.0,
            total_stock=0, total_value=0.0,
            last_refreshed_at=await _get_last_refreshed_at(session),
        )

    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(StockSnapshot.us_stock), 0),
                func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0),
                func.coalesce(func.sum(StockSnapshot.china_stock), 0),
                func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
            ).where(
                StockSnapshot.snapshot_date == latest_date,
                StockSnapshot.source == _REAL_STOCK_SOURCE,
            )
        )
    ).one()
    us_stock, us_value, cn_stock, cn_value = int(row[0]), float(row[1]), int(row[2]), float(row[3])

    return SummaryOut(
        total_skus=total_skus,
        total_us_stock=us_stock, total_us_value=us_value,
        total_china_stock=cn_stock, total_china_value=cn_value,
        total_stock=us_stock + cn_stock, total_value=us_value + cn_value,
        last_refreshed_at=await _get_last_refreshed_at(session),
    )


@router.get("/trends", response_model=list[TrendPoint])
async def get_trends(session: AsyncSession = Depends(get_session)):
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
    result = await session.execute(stmt)
    return [
        TrendPoint(
            snapshot_date=row[0],
            total_us_stock=int(row[1]), total_us_value=float(row[2]),
            total_china_stock=int(row[3]), total_china_value=float(row[4]),
        )
        for row in result.all()
    ]


@router.get("/goal-progress", response_model=GoalProgress)
async def get_goal_progress(session: AsyncSession = Depends(get_session)):
    first_date, latest_date = (
        await session.execute(
            select(
                func.min(StockSnapshot.snapshot_date),
                func.max(StockSnapshot.snapshot_date),
            ).where(StockSnapshot.source == _REAL_STOCK_SOURCE)
        )
    ).one()

    if first_date is None:
        return GoalProgress(
            initial_value=0.0, current_value=0.0,
            target_value=GOAL_TARGET_VALUE, deadline=GOAL_DEADLINE,
            value_reduction_pct=0.0,
        )

    async def _total_value(snap_date):
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0)
                    + func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0)
                ).where(
                    StockSnapshot.snapshot_date == snap_date,
                    StockSnapshot.source == _REAL_STOCK_SOURCE,
                )
            )
        ).one()
        return float(row[0])

    initial_value = await _total_value(first_date)
    current_value = await _total_value(latest_date)

    needed = initial_value - GOAL_TARGET_VALUE
    achieved = initial_value - current_value
    pct = (achieved / needed * 100) if needed > 0 else 0.0

    return GoalProgress(
        initial_value=round(initial_value, 2),
        current_value=round(current_value, 2),
        target_value=GOAL_TARGET_VALUE,
        deadline=GOAL_DEADLINE,
        value_reduction_pct=round(pct, 2),
    )
