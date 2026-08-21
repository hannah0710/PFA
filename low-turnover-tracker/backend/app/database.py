from sqlalchemy import text
from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL, DB_PATH

engine = create_async_engine(DATABASE_URL, echo=False)

async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# Columns added after the initial schema — SQLite create_all() only creates
# missing tables, not missing columns on an existing table, so on an
# already-seeded DB these need an explicit ALTER TABLE.
_NEW_STOCKSNAPSHOT_COLUMNS = {
    "ethel_current_stock": "INTEGER",
    "heller_current_stock": "INTEGER",
    "vernon_current_stock": "INTEGER",
    "ethel_expected_stock": "INTEGER",
    "heller_expected_stock": "INTEGER",
    "vernon_expected_stock": "INTEGER",
    "pending_transfer_stock": "INTEGER",
    "in_production_stock": "INTEGER",
    "api_last_updated": "DATETIME",
}

_NEW_PRODUCT_COLUMNS = {
    "us_landing_cost": "FLOAT",
    "china_fob_cost": "FLOAT",
}


async def _add_missing_columns(conn, table: str, columns: dict[str, str]) -> set[str]:
    """Add any missing columns to `table`. Returns the set of columns that were added."""
    result = await conn.execute(text(f"PRAGMA table_info({table})"))
    existing = {row[1] for row in result.fetchall()}
    added = set()
    for column, col_type in columns.items():
        if column not in existing:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
            added.add(column)
    return added


async def _backfill_product_cost_from_xlsx_snapshot(conn):
    """One-time backfill: Product.us_landing_cost / china_fob_cost used to live
    on the xlsx_import StockSnapshot row. Copy it onto the product once, then
    it becomes the master-data source of truth going forward (see
    IMPLEMENTATION_PLAN.md "Baseline correction: 2026-08 stock recount")."""
    await conn.execute(text("""
        UPDATE product
        SET us_landing_cost = (
            SELECT ss.us_landing_cost FROM stocksnapshot ss
            WHERE ss.product_id = product.id AND ss.source = 'xlsx_import'
            ORDER BY ss.snapshot_date ASC LIMIT 1
        ),
        china_fob_cost = (
            SELECT ss.china_fob_cost FROM stocksnapshot ss
            WHERE ss.product_id = product.id AND ss.source = 'xlsx_import'
            ORDER BY ss.snapshot_date ASC LIMIT 1
        )
        WHERE us_landing_cost IS NULL AND china_fob_cost IS NULL
        AND EXISTS (SELECT 1 FROM stocksnapshot ss WHERE ss.product_id = product.id AND ss.source = 'xlsx_import')
    """))


async def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
        await _add_missing_columns(conn, "stocksnapshot", _NEW_STOCKSNAPSHOT_COLUMNS)
        added_product_columns = await _add_missing_columns(conn, "product", _NEW_PRODUCT_COLUMNS)
        if added_product_columns:
            await _backfill_product_cost_from_xlsx_snapshot(conn)


async def get_session():
    async with async_session() as session:
        yield session
