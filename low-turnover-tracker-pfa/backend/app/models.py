from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel, Relationship


class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    sku: str = Field(unique=True, index=True)
    # Country of origin from the xlsx 原产地 column (越南 / 中国 / 美国). Display only.
    origin_country: Optional[str] = None
    image_filename: Optional[str] = None

    # Cost is master data maintained by this tracker. us_landing_cost comes from
    # the cost API's cost.msLandingCost; china_fob_cost from cost.originFobCost.
    # The inventory API never returns cost.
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
