"""Seed the database from the xlsx file."""

import asyncio
from datetime import date

from sqlmodel import select

from app.config import XLSX_PATH, IMAGES_DIR
from app.database import engine, init_db, async_session
from app.models import Product, StockSnapshot, ImportLog
from app.services.xlsx_parser import parse_xlsx, map_images_to_skus


async def seed():
    await init_db()

    # Check if already seeded
    async with async_session() as session:
        result = await session.execute(select(Product))
        if result.scalars().first() is not None:
            print("Database already seeded. Delete data/tracker.db to re-seed.")
            return

    print(f"Parsing {XLSX_PATH}...")
    records = parse_xlsx(XLSX_PATH)
    print(f"Parsed {len(records)} SKU records")

    brooklyn_count = sum(1 for r in records if r.is_brooklyn)
    print(f"  Brooklyn: {brooklyn_count}, US-only: {len(records) - brooklyn_count}")

    # Extract images
    print("Extracting images...")
    sku_images = map_images_to_skus(XLSX_PATH, IMAGES_DIR)
    print(f"  Extracted {len(sku_images)} images")

    # Seed database
    snapshot_date = date(2024, 7, 29)  # Date from the filename

    async with async_session() as session:
        for rec in records:
            product = Product(
                sku=rec.sku,
                is_brooklyn=rec.is_brooklyn,
                image_filename=sku_images.get(rec.sku),
            )
            session.add(product)
            await session.flush()  # Get the product.id

            snapshot = StockSnapshot(
                product_id=product.id,
                snapshot_date=snapshot_date,
                source="xlsx_import",
                us_stock=rec.us_stock,
                us_landing_cost=rec.us_landing_cost,
                us_stock_value=rec.us_stock_value,
                china_stock=rec.china_stock,
                china_fob_cost=rec.china_fob_cost,
                china_stock_value=rec.china_stock_value,
            )
            session.add(snapshot)

        log = ImportLog(
            source=str(XLSX_PATH),
            snapshot_date=snapshot_date,
            products_imported=len(records),
        )
        session.add(log)
        await session.commit()

    print(f"Seeded {len(records)} products with snapshots.")


if __name__ == "__main__":
    asyncio.run(seed())
