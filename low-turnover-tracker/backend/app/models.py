from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Relationship


class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    sku: str = Field(unique=True, index=True)
    is_brooklyn: bool = Field(default=False)
    image_filename: Optional[str] = None

    snapshots: list["StockSnapshot"] = Relationship(back_populates="product")


class StockSnapshot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", index=True)
    snapshot_date: date = Field(index=True)
    source: str = Field(default="xlsx_import")

    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None

    product: Optional[Product] = Relationship(back_populates="snapshots")


class ImportLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    import_date: datetime = Field(default_factory=datetime.utcnow)
    source: str
    snapshot_date: date
    products_imported: int
    status: str = "success"
