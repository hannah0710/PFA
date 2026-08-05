from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    snapshot_date: date
    source: str
    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    is_brooklyn: bool
    image_filename: Optional[str] = None
    latest_snapshot: Optional[SnapshotOut] = None
    previous_snapshot: Optional[SnapshotOut] = None


class ProductDetail(ProductOut):
    snapshots: list[SnapshotOut] = []


class SnapshotDateOut(BaseModel):
    snapshot_date: date
    count: int


class SummaryOut(BaseModel):
    total_skus: int
    brooklyn_skus: int
    total_us_stock: int
    total_us_value: float
    total_china_stock: int
    total_china_value: float
    total_stock: int
    total_value: float


class TrendPoint(BaseModel):
    snapshot_date: date
    total_us_stock: int
    total_us_value: float
    total_china_stock: int
    total_china_value: float


class GoalProgress(BaseModel):
    initial_value: float
    current_value: float
    target_value: float
    deadline: str
    value_reduction_pct: float
