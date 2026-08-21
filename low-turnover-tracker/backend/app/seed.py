"""Seed the database's product roster and cost reference data from the xlsx file.

The xlsx is only used here for: which SKUs to track, is_brooklyn, product
images, and cost (us_landing_cost / china_fob_cost — the warehouse API never
returns cost, see IMPLEMENTATION_PLAN.md "Warehouse API Integration"). Stock
*quantities* in the xlsx come from a manual count and are not trustworthy
enough to seed as a tracking baseline, so no StockSnapshot is created here —
the first real stock levels come from the warehouse API refresh instead.
"""

import asyncio

from sqlmodel import select

from app.config import XLSX_PATH, IMAGES_DIR
from app.database import engine, init_db, async_session
from app.models import Product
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

    async with async_session() as session:
        for rec in records:
            product = Product(
                sku=rec.sku,
                is_brooklyn=rec.is_brooklyn,
                image_filename=sku_images.get(rec.sku),
                us_landing_cost=rec.us_landing_cost,
                china_fob_cost=rec.china_fob_cost,
            )
            session.add(product)
        await session.commit()

    print(f"Seeded {len(records)} products. Run a warehouse API refresh to get the first stock snapshot.")


if __name__ == "__main__":
    asyncio.run(seed())
