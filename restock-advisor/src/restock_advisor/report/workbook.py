"""The xlsx deliverable: actions, the washed data, and a run manifest."""

from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from restock_advisor.models import Decision, ProductRow
from restock_advisor.report.labels import chinese_action

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_GROUP_FILL = PatternFill("solid", fgColor="2E5395")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_INT = "#,##0"
_DEC = "0.0"

#: Per-warehouse metrics, as (column label, ProductRow.warehouses[...] attr).
#: Lock metrics carry their pending-approval companion as a separate column —
#: the Excel export has no equivalent, and a rule must say which it means.
_WAREHOUSE_METRICS: list[tuple[str, str]] = [
    ("Retail Saleable", "retail_saleable"),
    ("Retail Awaiting Receipt", "retail_wait_receive"),
    ("Transfer Awaiting Receipt", "transfer_wait_receive"),
    ("Wholesale Saleable", "wholesale_saleable"),
    ("Wholesale Expected", "wholesale_expected"),
    ("Locked Local WH", "wholesale_locked_local"),
    ("Locked Local WH (pending)", "wholesale_locked_local_pending"),
    ("Locked Transfer", "wholesale_locked_transfer"),
    ("Locked Transfer (pending)", "wholesale_locked_transfer_pending"),
    ("Locked Expected", "wholesale_locked_expected"),
    ("Locked Expected (pending)", "wholesale_locked_expected_pending"),
]

#: Leading per-product columns, as (label, accessor, number format).
_LEAD_COLUMNS: list[tuple[str, str, Optional[str]]] = [
    ("Rank", "_rank", _INT),
    ("SKU", "sku", None),
    ("Description", "name", None),
    ("Category", "category", None),
    ("Case Pack", "case_pack", _INT),
    ("Sales 7d", "sales_past_7d", _INT),
    ("Avg/day 7d", "avg_daily_7d", _DEC),
    ("Sales 30d", "sales_past_30d", _INT),
    ("Avg/day 30d", "avg_daily_30d", _DEC),
    ("Retail Saleable (all WH)", "total_retail_saleable", _INT),
    ("Days Cover 7d", "days_cover_7d", _DEC),
    ("Est. Stockout", "stockout_date_7d", None),
    ("Incoming", "total_incoming", _INT),
    ("Locked (all WH)", "total_locked", _INT),
    ("Locked incl. pending", "total_locked_incl_pending", _INT),
    ("Sold Out At", "_soldout", None),
    ("Duplicate SKU", "_duplicate", None),
]


def _style_header(cell, fill=_HEADER_FILL) -> None:
    cell.fill = fill
    cell.font = _HEADER_FONT
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _lead_value(product: ProductRow, attr: str, rank: int):
    if attr == "_rank":
        return rank
    if attr == "_soldout":
        return ", ".join(sorted(product.soldout_warehouses))
    if attr == "_duplicate":
        return "yes" if product.duplicate_sku else ""
    return getattr(product, attr)


def write_workbook(
    path: Path,
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    decisions: Sequence[Decision],
    manifest: dict,
) -> Path:
    workbook = Workbook()

    _write_actions(workbook.active, decisions, products)
    _write_products(workbook.create_sheet("Top Sellers"), products, warehouses)
    _write_manifest(workbook.create_sheet("Run Info"), manifest)

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def _write_actions(sheet, decisions: Sequence[Decision], products: Sequence[ProductRow]) -> None:
    sheet.title = "Actions"
    descriptions = {p.product_id: p.name for p in products}
    case_packs = {p.product_id: p.case_pack for p in products}

    # `details` keys are rule-specific and optional, so a rule that doesn't
    # measure cover simply leaves those cells blank.
    columns: list[tuple[str, str, Optional[str], int]] = [
        ("SKU", "sku", None, 18),
        ("Description", "description", None, 44),
        ("Action", "action", None, 20),
        # Chinese header to match its contents — the column exists for the
        # people who execute these in the ERP.
        ("操作类型", "_zh", None, 24),
        ("From WH", "from_warehouse", None, 13),
        ("To WH", "to_warehouse", None, 13),
        ("Order Qty", "quantity", _INT, 11),
        ("Cases", "quantity_cases", _INT, 8),
        ("Lock Against", "source_pool", None, 13),
        ("Case Pack", "case_pack", _INT, 11),
        ("Shortfall", "detail:shortfall", _INT, 11),
        ("Source Avail", "detail:source_available", _INT, 13),
        ("Unfilled", "detail:unfilled", _INT, 10),
        ("Cover Days", "detail:cover_days", _DEC, 11),
        ("Required Days", "detail:required_days", _DEC, 13),
        ("Check", "_review", None, 8),
        ("Reason", "reason", None, 70),
        ("Rule", "rule_id", None, 17),
    ]

    for index, (label, _, _, _) in enumerate(columns, start=1):
        _style_header(sheet.cell(row=1, column=index, value=label))

    if not decisions:
        # An empty sheet reads as "nothing to do"; say what it actually means.
        sheet.cell(
            row=2,
            column=1,
            value="No decision rules are configured yet — see the Top Sellers sheet.",
        ).font = Font(italic=True)

    # Biggest gaps first — that's the order someone works the list in.
    ordered = sorted(decisions, key=lambda d: -(d.quantity or 0))
    for row_index, decision in enumerate(ordered, start=2):
        for col_index, (_, attr, fmt, _) in enumerate(columns, start=1):
            if attr == "description":
                value = descriptions.get(decision.product_id, "")
            elif attr == "case_pack":
                value = case_packs.get(decision.product_id)
            elif attr == "_zh":
                value = chinese_action(decision)
            elif attr == "_review":
                value = "yes" if decision.needs_review else ""
            elif attr.startswith("detail:"):
                value = decision.details.get(attr.split(":", 1)[1])
            else:
                value = getattr(decision, attr)
            cell = sheet.cell(row=row_index, column=col_index, value=value)
            if fmt:
                cell.number_format = fmt

    for index, (_, _, _, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    if ordered:
        sheet.auto_filter.ref = (
            f"A1:{get_column_letter(len(columns))}{1 + len(ordered)}"
        )


def _write_products(
    sheet, products: Sequence[ProductRow], warehouses: Sequence[str]
) -> None:
    # Two header rows: metric group on top, warehouse underneath. 44 warehouse
    # columns are unreadable otherwise.
    for index, (label, _, _) in enumerate(_LEAD_COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index, value=label)
        _style_header(cell)
        sheet.merge_cells(start_row=1, start_column=index, end_row=2, end_column=index)

    column = len(_LEAD_COLUMNS) + 1
    for label, _ in _WAREHOUSE_METRICS:
        start = column
        for warehouse in warehouses:
            cell = sheet.cell(row=2, column=column, value=warehouse)
            _style_header(cell)
            column += 1
        group = sheet.cell(row=1, column=start, value=label)
        _style_header(group, _GROUP_FILL)
        if len(warehouses) > 1:
            sheet.merge_cells(
                start_row=1, start_column=start, end_row=1, end_column=column - 1
            )

    for offset, product in enumerate(products):
        row = 3 + offset
        rank = offset + 1
        for index, (_, attr, fmt) in enumerate(_LEAD_COLUMNS, start=1):
            cell = sheet.cell(row=row, column=index, value=_lead_value(product, attr, rank))
            if fmt:
                cell.number_format = fmt

        column = len(_LEAD_COLUMNS) + 1
        for _, attr in _WAREHOUSE_METRICS:
            for warehouse in warehouses:
                stock = product.warehouses.get(warehouse)
                cell = sheet.cell(
                    row=row,
                    column=column,
                    value=getattr(stock, attr) if stock else None,
                )
                cell.number_format = _INT
                column += 1

    widths = [6, 20, 46, 20, 10, 10, 11, 10, 11, 14, 12, 13, 11, 13, 14, 16, 12]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for index in range(len(_LEAD_COLUMNS) + 1, column):
        sheet.column_dimensions[get_column_letter(index)].width = 12
    sheet.row_dimensions[1].height = 30
    sheet.freeze_panes = sheet.cell(row=3, column=3)
    sheet.auto_filter.ref = (
        f"A2:{get_column_letter(column - 1)}{2 + len(products)}"
    )


def _write_manifest(sheet, manifest: dict) -> None:
    for index, header in enumerate(["Field", "Value"], start=1):
        _style_header(sheet.cell(row=1, column=index, value=header))
    for row_index, (key, value) in enumerate(manifest.items(), start=2):
        sheet.cell(row=row_index, column=1, value=key)
        sheet.cell(row=row_index, column=2, value=str(value))
    sheet.column_dimensions["A"].width = 28
    sheet.column_dimensions["B"].width = 80


def build_manifest(
    *,
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    total_available: int,
    active: int,
    top_n: int,
    filter_: dict,
    source: str,
    decisions: int = 0,
    blocked: Optional[dict[str, int]] = None,
) -> dict:
    return {
        "Generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Source": source,
        "Products in report": len(products),
        "Requested top N": top_n,
        "Sold in last 7 days": f"{active} of {len(products)}",
        "Rows matching filter (server)": total_available,
        "Warehouses": ", ".join(warehouses),
        "Actions": decisions,
        # Counts only — these rows are deliberately absent from the Actions
        # sheet. The two reasons mean different things, so they stay apart.
        **{
            f"Shortfalls skipped — {reason}": count
            for reason, count in sorted((blocked or {}).items())
        },
        "Filter": filter_,
    }
