"""Seed the Product roster (SKU, origin country, image) from data/source.xlsx.

No StockSnapshot and no cost are written here — stock comes from the inventory
API and cost from the cost API on the first refresh.
"""

import asyncio

from sqlmodel import select

from app.config import IMAGES_DIR, XLSX_PATH
from app.database import async_session, init_db
from app.models import Product
from app.services.xlsx_parser import map_images_to_skus, parse_xlsx


async def seed():
    await init_db()
    async with async_session() as session:
        if (await session.execute(select(Product))).scalars().first() is not None:
            print("Database already seeded. Delete data/tracker.db to re-seed.")
            return

    records = parse_xlsx(XLSX_PATH)
    print(f"Parsed {len(records)} SKU records")
    sku_images = map_images_to_skus(XLSX_PATH, IMAGES_DIR)
    print(f"Extracted {len(sku_images)} images")

    async with async_session() as session:
        for rec in records:
            session.add(
                Product(
                    sku=rec.sku,
                    origin_country=rec.origin_country,
                    image_filename=sku_images.get(rec.sku),
                )
            )
        await session.commit()
    print(f"Seeded {len(records)} products. Run a warehouse refresh for the first snapshot.")


if __name__ == "__main__":
    asyncio.run(seed())
