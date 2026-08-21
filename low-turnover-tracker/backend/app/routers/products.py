from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import IMAGES_DIR
from app.database import get_session
from app.models import Product, StockSnapshot
from app.schemas import ProductOut, ProductDetail, SnapshotOut

router = APIRouter(prefix="/api/products", tags=["products"])

# The xlsx's stock quantities came from an unreliable manual count and were
# never written as a snapshot (see IMPLEMENTATION_PLAN.md "Baseline
# correction") — only "warehouse_api" snapshots represent real stock levels.
_REAL_STOCK_SOURCE = "warehouse_api"


@router.get("", response_model=list[ProductOut])
async def list_products(
    brooklyn_only: bool = Query(False),
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Product)
    if brooklyn_only:
        stmt = stmt.where(Product.is_brooklyn == True)
    if search:
        stmt = stmt.where(Product.sku.ilike(f"%{search}%"))
    if sort_by == "sku":
        stmt = stmt.order_by(Product.sku)
    else:
        stmt = stmt.order_by(Product.id)

    result = await session.execute(stmt)
    products = result.scalars().all()

    # Fetch full snapshot history (ascending) for each product: oldest is the
    # baseline, newest is latest, one before that is previous.
    out = []
    for p in products:
        snap_stmt = (
            select(StockSnapshot)
            .where(StockSnapshot.product_id == p.id, StockSnapshot.source == _REAL_STOCK_SOURCE)
            .order_by(StockSnapshot.snapshot_date.asc())
        )
        snap_result = await session.execute(snap_stmt)
        snaps = snap_result.scalars().all()

        baseline = SnapshotOut.model_validate(snaps[0]) if snaps else None
        latest = SnapshotOut.model_validate(snaps[-1]) if snaps else None
        previous = SnapshotOut.model_validate(snaps[-2]) if len(snaps) >= 2 else None

        out.append(
            ProductOut(
                id=p.id,
                sku=p.sku,
                is_brooklyn=p.is_brooklyn,
                image_filename=p.image_filename,
                latest_snapshot=latest,
                previous_snapshot=previous,
                baseline_snapshot=baseline,
            )
        )
    return out


@router.get("/{sku}", response_model=ProductDetail)
async def get_product(sku: str, session: AsyncSession = Depends(get_session)):
    stmt = select(Product).where(Product.sku == sku)
    result = await session.execute(stmt)
    product = result.scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    snap_stmt = (
        select(StockSnapshot)
        .where(StockSnapshot.product_id == product.id, StockSnapshot.source == _REAL_STOCK_SOURCE)
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    snap_result = await session.execute(snap_stmt)
    snapshots = snap_result.scalars().all()

    return ProductDetail(
        id=product.id,
        sku=product.sku,
        is_brooklyn=product.is_brooklyn,
        image_filename=product.image_filename,
        latest_snapshot=SnapshotOut.model_validate(snapshots[-1]) if snapshots else None,
        snapshots=[SnapshotOut.model_validate(s) for s in snapshots],
    )


@router.get("/{sku}/history", response_model=list[SnapshotOut])
async def get_product_history(sku: str, session: AsyncSession = Depends(get_session)):
    stmt = select(Product).where(Product.sku == sku)
    result = await session.execute(stmt)
    product = result.scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    snap_stmt = (
        select(StockSnapshot)
        .where(StockSnapshot.product_id == product.id, StockSnapshot.source == _REAL_STOCK_SOURCE)
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    snap_result = await session.execute(snap_stmt)
    return [SnapshotOut.model_validate(s) for s in snap_result.scalars().all()]


@router.get("/{sku}/image")
async def get_product_image(sku: str, session: AsyncSession = Depends(get_session)):
    stmt = select(Product).where(Product.sku == sku)
    result = await session.execute(stmt)
    product = result.scalars().first()
    if not product or not product.image_filename:
        raise HTTPException(status_code=404, detail="Image not found")

    image_path = IMAGES_DIR / product.image_filename
    if not image_path.exists():
        raise HTTPException(status_code=404, detail="Image file not found")

    return FileResponse(image_path)
