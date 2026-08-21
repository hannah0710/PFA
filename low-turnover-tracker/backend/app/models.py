from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel, Relationship


class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    sku: str = Field(unique=True, index=True)
    is_brooklyn: bool = Field(default=False)
    image_filename: Optional[str] = None

    # Cost is reference/master data maintained by this tracker (the warehouse
    # API never returns it — see IMPLEMENTATION_PLAN.md "Warehouse API
    # Integration"). It lives on the product, not on individual snapshots,
    # since it doesn't come from a time-series source.
    us_landing_cost: Optional[float] = None
    china_fob_cost: Optional[float] = None

    snapshots: list["StockSnapshot"] = Relationship(back_populates="product")


class StockSnapshot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", index=True)
    snapshot_date: date = Field(index=True)
    source: str = Field(default="warehouse_api")

    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None

    # Warehouse API breakdown (see IMPLEMENTATION_PLAN.md "Warehouse API Integration")
    ethel_current_stock: Optional[int] = None
    heller_current_stock: Optional[int] = None
    vernon_current_stock: Optional[int] = None
    ethel_expected_stock: Optional[int] = None
    heller_expected_stock: Optional[int] = None
    vernon_expected_stock: Optional[int] = None
    pending_transfer_stock: Optional[int] = None
    in_production_stock: Optional[int] = None
    api_last_updated: Optional[datetime] = None

    product: Optional[Product] = Relationship(back_populates="snapshots")


class ImportLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    import_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str
    snapshot_date: date
    products_imported: int
    status: str = "success"
