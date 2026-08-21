from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.models import StockSnapshot
from app.schemas import ImportRequest, ImportResult, SnapshotDateOut
from app.services.snapshot_service import import_from_warehouse_api
from app.services.warehouse_api import WarehouseAPIError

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


@router.post("/import", response_model=ImportResult)
async def trigger_warehouse_import(
    payload: ImportRequest = ImportRequest(),
    session: AsyncSession = Depends(get_session),
):
    try:
        result = await import_from_warehouse_api(session, sku_list=payload.sku_list)
    except WarehouseAPIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return ImportResult(**result)
