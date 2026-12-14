"""TEMU's order export (Seller Center → Orders → Export) → Orders.

Row 1 is a shipping notice; the header row is the one with "Order ID". One
row per order item; several rows share an Order ID when an order has several
SKUs.
"""

from typing import Any

from pfa_tools.tools.temu_management.shipping import tables
from pfa_tools.tools.temu_management.shipping.models import Line, Order

#: Item statuses that are not to be shipped.
_DROP_STATUSES = ("cancel", "refund")


def _qty(row: dict[str, Any]) -> int:
    to_ship = tables.pick(row, "quantity to ship")
    if to_ship not in (None, ""):
        return int(tables.number(to_ship))
    return int(tables.number(tables.pick(row, "quantity purchased")))


def parse(data: bytes, filename: str = "") -> list[Order]:
    """Orders with something left to ship, in file order."""
    rows = tables.rows(tables.cells(data, filename), "Order ID")
    orders: dict[str, Order] = {}
    for row in rows:
        order_id = tables.text(tables.pick(row, "Order ID"))
        sku = tables.text(tables.pick(row, "SKU ID"))
        if not order_id or not sku:
            continue
        item_status = tables.text(tables.pick(row, "order item status")).lower()
        qty = _qty(row)
        # Shipped items have nothing left to ship (quantity to ship 0).
        if qty <= 0 or any(s in item_status for s in _DROP_STATUSES):
            continue
        order = orders.get(order_id)
        if order is None:
            order = orders[order_id] = Order(
                order_id=order_id,
                lines=[],
                status=tables.text(tables.pick(row, "order status")),
                recipient=tables.text(tables.pick(row, "recipient name")),
                phone=tables.text(tables.pick(row, "recipient phone number")),
                address1=tables.text(tables.pick(row, "ship address 1")),
                address2=" ".join(filter(None, [
                    tables.text(tables.pick(row, "ship address 2")),
                    tables.text(tables.pick(row, "ship address 3")),
                ])),
                city=tables.text(tables.pick(row, "ship city")),
                state=tables.text(tables.pick(row, "ship state")),
                zip=tables.text(tables.pick(row, contains=["ship postal code"])),
                country=tables.text(tables.pick(row, "ship country")),
                purchase_date=tables.text(tables.pick(row, "purchase date")),
                latest_ship=tables.text(tables.pick(row, "latest shipping time")),
                tracking=tables.text(tables.pick(row, "tracking number", contains=["tracking"])),
            )
        order.lines.append(Line(
            item_id=tables.text(tables.pick(row, "Order item ID")),
            sku_id=sku,
            quantity=qty,
            name=tables.text(tables.pick(row, "product name")),
            variation=tables.text(tables.pick(row, "variation")),
        ))
    return list(orders.values())


def tracking_numbers(data: bytes, filename: str = "") -> dict[str, str]:
    """Order ID → tracking number from an export taken after buying labels
    (every row, whatever its status)."""
    rows = tables.rows(tables.cells(data, filename), "Order ID")
    out: dict[str, str] = {}
    for row in rows:
        order_id = tables.text(tables.pick(row, "Order ID"))
        tracking = tables.text(tables.pick(row, "tracking number", contains=["tracking"]))
        if order_id and tracking:
            out[order_id] = tracking
    return out
