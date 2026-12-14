"""The data a batch of TEMU orders carries through the steps."""

from typing import Optional

from pydantic import BaseModel, Field


class Line(BaseModel):
    """One TEMU order item: a shop SKU (TEMU SKU ID) and how many."""
    item_id: str = ""
    sku_id: str
    quantity: int
    name: str = ""
    variation: str = ""


class Package(BaseModel):
    length_in: float = 0
    width_in: float = 0
    height_in: float = 0
    weight_oz: float = 0
    #: auto: computed; manual: typed on the page (kept over recomputes).
    source: str = "auto"
    #: Why it couldn't be computed, if it couldn't (missing size, unmapped SKU).
    problem: str = ""
    #: The stack before buffers, for the page: "3×1×1 of OS140-K (5.2×5.2×17.5 cm)".
    detail: str = ""

    @property
    def weight_lb(self) -> float:
        return self.weight_oz / 16


class Order(BaseModel):
    order_id: str
    lines: list[Line]
    status: str = ""
    recipient: str = ""
    phone: str = ""
    address1: str = ""
    address2: str = ""
    city: str = ""
    state: str = ""
    zip: str = ""
    country: str = ""
    purchase_date: str = ""
    latest_ship: str = ""
    tracking: str = ""
    warehouse: str = ""
    #: manual if chosen on the page; else how it was chosen.
    warehouse_source: str = ""
    warehouse_note: str = ""
    package: Package = Field(default_factory=Package)
    #: 0-based pages of the uploaded label PDF that carry this order's tracking.
    label_pages: list[int] = Field(default_factory=list)
    #: my168 progress for this order.
    my168_id: str = ""
    imported: bool = False
    labeled: bool = False
    confirmed: bool = False
    my168_status: str = ""
    error: str = ""
    #: Left out of this batch on the page.
    skip: bool = False


class Batch(BaseModel):
    id: str
    created_at: str
    report_name: str = ""
    orders: list[Order]
    #: TEMU SKU ID → what my168 ships for it, as read at the last "prepare":
    #: [{retail, item, quantity, name, unit_weight_g}]
    sku_map: dict[str, list[dict]] = Field(default_factory=dict)
    #: TEMU SKU IDs in the batch with no my168 product yet.
    missing_skus: list[str] = Field(default_factory=list)
    #: Retail SKU → {warehouse: pieces} as read for the warehouse choice.
    stock: dict[str, dict[str, float]] = Field(default_factory=dict)
    stock_at: str = ""
    label_file: str = ""
    #: Label PDF pages no order's tracking number was found on.
    unmatched_pages: list[int] = Field(default_factory=list)
    log: list[str] = Field(default_factory=list)

    def order(self, order_id: str) -> Optional[Order]:
        return next((o for o in self.orders if o.order_id == order_id), None)
