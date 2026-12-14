"""The two spreadsheets: the label-buying list and my168's order import file."""

import io
from typing import Iterable, Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.my168.client import ORDER_TEMPLATE_COLUMNS
from pfa_tools.tools.temu_management.shipping import my168_template
from pfa_tools.tools.temu_management.shipping.label_size import lb_oz
from pfa_tools.tools.temu_management.shipping.models import Batch, Order


def _head(ws, headers: list[str], widths: Iterable[int]) -> None:
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="EEEEEE")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate(widths):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i + 1)].width = w
    ws.freeze_panes = "A2"


def _bytes(wb) -> bytes:
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_buy(batch: Batch) -> list[Order]:
    """Orders that still need a label: not left out, not in my168 yet, and
    without a tracking number (which means a label was bought already)."""
    return [o for o in batch.orders if not o.skip and not o.imported and not o.tracking]


def purchase_list(batch: Batch) -> bytes:
    """What to buy on TEMU, one sheet per warehouse (ship-from address)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    groups: dict[str, list[Order]] = {}
    for o in to_buy(batch):
        groups.setdefault(o.warehouse or tr("未分仓", "No warehouse"), []).append(o)
    headers = [
        "Order ID", tr("仓库", "Warehouse"), "SKU ID × Qty", tr("收件州", "State"),
        "Length (in)", "Width (in)", "Height (in)", "Weight (lb)", "Weight (oz)",
        tr("计算说明", "How computed"), tr("问题", "Problem"),
    ]
    for name, orders in sorted(groups.items()):
        ws = wb.create_sheet(name[:31].replace("/", "-"))
        _head(ws, headers, (28, 12, 30, 8, 10, 10, 10, 11, 11, 50, 40))
        for o in orders:
            p = o.package
            ws.append([
                o.order_id, o.warehouse,
                ", ".join(f"{l.sku_id}×{l.quantity}" for l in o.lines), o.state,
                p.length_in or None, p.width_in or None, p.height_in or None,
                *(lb_oz(p.weight_oz) if p.weight_oz else (None, None)),
                p.detail, "; ".join(filter(None, [p.problem, "" if o.warehouse else o.warehouse_note])),
            ])
    if not wb.sheetnames:
        wb.create_sheet("Orders")
    return _bytes(wb)


def order_rows(batch: Batch, shop_name: str, orders: Iterable[Order]) -> list[list]:
    """my168's online-order template rows: one per order item. Filled the same
    way as the manual sheet: shop, warehouse, order, shop SKU, quantity,
    tracking, state."""
    col = {name: i for i, name in enumerate(ORDER_TEMPLATE_COLUMNS)}
    out = []
    for o in orders:
        for line in o.lines:
            row: list = [None] * len(ORDER_TEMPLATE_COLUMNS)
            row[col["Shop Name"]] = shop_name
            row[col["Shipping Warehouse"]] = o.warehouse
            row[col["Order Number"]] = o.order_id
            row[col["Product SKU"]] = line.sku_id
            row[col["Quantity"]] = line.quantity
            row[col["Tracking Number"]] = o.tracking
            row[col["State"]] = o.state
            out.append(row)
    return out


def order_import(batch: Batch, shop_name: str, orders: Iterable[Order], template: Optional[bytes] = None) -> bytes:
    """The import file: written into my168's own template when there is one
    (my168 refuses a look-alike), else a plain workbook with its columns."""
    rows = order_rows(batch, shop_name, orders)
    if template:
        return my168_template.fill(template, [
            {h: (v if v is None or isinstance(v, int) else str(v)) for h, v in zip(ORDER_TEMPLATE_COLUMNS, row)}
            for row in rows
        ])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(ORDER_TEMPLATE_COLUMNS)
    for row in rows:
        # Text cells, so 15-digit SKU ids aren't turned into floats.
        ws.append([v if v is None or isinstance(v, int) else str(v) for v in row])
    for c in ws[1]:
        c.font = Font(bold=True)
    return _bytes(wb)
