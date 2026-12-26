from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import IMAGES_DIR
from app.database import get_session
from app.models import Product, StockSnapshot
from app.schemas import ProductOut, ProductDetail, SnapshotOut

router = APIRouter(prefix="/api/products", tags=["products"])

_REAL_STOCK_SOURCE = "warehouse_api"


async def _snaps(session: AsyncSession, product_id: int) -> list[StockSnapshot]:
    stmt = (
        select(StockSnapshot)
        .where(
            StockSnapshot.product_id == product_id,
            StockSnapshot.source == _REAL_STOCK_SOURCE,
        )
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


@router.get("", response_model=list[ProductOut])
async def list_products(
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Product)
    if search:
        stmt = stmt.where(Product.sku.ilike(f"%{search}%"))
    stmt = stmt.order_by(Product.sku if sort_by == "sku" else Product.id)

    products = (await session.execute(stmt)).scalars().all()
    out = []
    for p in products:
        snaps = await _snaps(session, p.id)
        out.append(
            ProductOut(
                id=p.id,
                sku=p.sku,
                origin_country=p.origin_country,
                image_filename=p.image_filename,
                baseline_snapshot=SnapshotOut.model_validate(snaps[0]) if snaps else None,
                latest_snapshot=SnapshotOut.model_validate(snaps[-1]) if snaps else None,
                previous_snapshot=SnapshotOut.model_validate(snaps[-2]) if len(snaps) >= 2 else None,
            )
        )
    return out


@router.get("/{sku}", response_model=ProductDetail)
async def get_product(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    snaps = await _snaps(session, product.id)
    return ProductDetail(
        id=product.id,
        sku=product.sku,
        origin_country=product.origin_country,
        image_filename=product.image_filename,
        latest_snapshot=SnapshotOut.model_validate(snaps[-1]) if snaps else None,
        snapshots=[SnapshotOut.model_validate(s) for s in snaps],
    )


@router.get("/{sku}/history", response_model=list[SnapshotOut])
async def get_product_history(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return [SnapshotOut.model_validate(s) for s in await _snaps(session, product.id)]


@router.get("/{sku}/image")
async def get_product_image(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product or not product.image_filename:
        raise HTTPException(status_code=404, detail="Image not found")
    image_path = IMAGES_DIR / product.image_filename
    if not image_path.exists():
        raise HTTPException(status_code=404, detail="Image file not found")
    return FileResponse(image_path)
