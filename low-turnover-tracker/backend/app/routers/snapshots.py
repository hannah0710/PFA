from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.models import StockSnapshot
from app.schemas import SnapshotDateOut

router = APIRouter(prefix="/api/snapshots", tags=["snapshots"])


@router.get("", response_model=list[SnapshotDateOut])
async def list_snapshot_dates(session: AsyncSession = Depends(get_session)):
    stmt = (
        select(StockSnapshot.snapshot_date, func.count().label("count"))
        .group_by(StockSnapshot.snapshot_date)
        .order_by(StockSnapshot.snapshot_date.desc())
    )
    result = await session.execute(stmt)
    return [
        SnapshotDateOut(snapshot_date=row[0], count=row[1])
        for row in result.all()
    ]
