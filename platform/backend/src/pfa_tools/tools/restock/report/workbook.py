"""The xlsx deliverable: actions, the washed data, and a run manifest."""

import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence, Union

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.boss import source_name
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.products import display_code
from pfa_tools.tools.restock.report.labels import (
    basis_zh,
    blocked_reason_zh,
    chinese_action,
    cross_region_notes_zh,
    hint_region_zh,
    hint_text_zh,
    hint_type_zh,
    status_zh,
    listing_alert_text_zh,
    listing_alert_zh,
    px_reason_zh,
)
from pfa_tools.tools.restock.rules.lock_cover import ListingAlert
from pfa_tools.tools.restock.rules.release import ReleaseHint
from pfa_tools.tools.restock.rules.priority import (
    RANK,
    RegionPriority,
    attention_rows,
    index_by_product_region,
    priority_for_decision,
)

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_GROUP_FILL = PatternFill("solid", fgColor="2E5395")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_INT = "#,##0"
_DEC = "0.0"

#: Priority-tier cell fills — P0/P1 warm, PX distinct (a different kind of
#: stuck, not "more urgent"), P2/blank left unstyled.
_PRIORITY_FILL = {
    "P0": PatternFill("solid", fgColor="FF6B6B"),
    "P1": PatternFill("solid", fgColor="FFD966"),
    "PX": PatternFill("solid", fgColor="7030A0"),
}
_PRIORITY_FONT = {"PX": Font(color="FFFFFF", bold=True)}


def _style_priority_cell(cell) -> None:
    fill = _PRIORITY_FILL.get(cell.value)
    if fill:
        cell.fill = fill
    font = _PRIORITY_FONT.get(cell.value)
    if font:
        cell.font = font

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
#: The Chinese lead-column headers in English.
_LEAD_EN = {"销售状态": "Sales status", "需求日均": "Demand / day", "需求依据": "Demand basis"}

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
    ("销售状态", "_status", None),
    ("需求日均", "demand_daily", _DEC),
    ("需求依据", "_basis", None),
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
    if attr == "_status":
        return status_zh(product)
    if attr == "_basis":
        return basis_zh(product)
    return getattr(product, attr)


def write_workbook(
    path: Path,
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    decisions: Sequence[Decision],
    manifest: dict,
    priorities: Sequence[RegionPriority] = (),
    listing: Sequence[ListingAlert] = (),
    hints: Sequence[ReleaseHint] = (),
    codes: Optional[dict] = None,
) -> Path:
    workbook = Workbook()
    index = index_by_product_region(priorities)

    _write_actions(workbook.active, decisions, products, index)
    _write_attention(
        workbook.create_sheet("Attention"), priorities, products,
        cross_region_notes_zh(decisions),
    )
    listing_sheet, hints_sheet = tr("Listing 调整", "Listing"), tr("提示", "Hints")
    _write_listing(workbook.create_sheet(listing_sheet), listing, products)
    _write_hints(workbook.create_sheet(hints_sheet), hints, products)
    _write_products(workbook.create_sheet("Top Sellers"), products, warehouses)
    _write_manifest(workbook.create_sheet("Run Info"), manifest)

    # People work in 货号 (the wholesale number), not the retail SKU: relabel
    # every SKU column, keeping the retail SKU alongside where it helps match.
    for name, header_row, keep_retail in (
        ("Actions", 1, True), ("Attention", 1, False), (listing_sheet, 1, False),
        (hints_sheet, 1, False), ("Top Sellers", 1, True),
    ):
        _apply_codes(workbook[name], codes or {}, header_row, keep_retail)

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def _flavours(sku: str) -> str:
    """A flavour family's label ("60140（2 口味，按 GREY 计）", see units.py) in
    the request's language; any other SKU as is."""
    en = re.sub(r"（(\d+) 口味，按 (.+?) 计）", r" (\1 flavours, as \2)", sku)
    return tr(sku, re.sub(r"（(\d+) 口味）", r" (\1 flavours)", en))


def _apply_codes(sheet, codes: dict, header_row: int, keep_retail: bool) -> None:
    col = next(
        (c.column for c in sheet[header_row] if c.value == "SKU"), None
    )
    if col is None:
        return
    sheet.cell(row=header_row, column=col, value=tr("货号", "Code"))
    first = header_row + (2 if sheet.title == "Top Sellers" else 1)
    extra = sheet.max_column + 1 if keep_retail else None
    if extra:
        _style_header(sheet.cell(row=header_row, column=extra, value=tr("电商 SKU", "E-com SKU")))
        sheet.column_dimensions[get_column_letter(extra)].width = 24
    for row in range(first, sheet.max_row + 1):
        cell = sheet.cell(row=row, column=col)
        if not isinstance(cell.value, str) or not cell.value:
            continue
        retail = cell.value
        cell.value = display_code(retail, codes)
        if extra:
            sheet.cell(row=row, column=extra, value=_flavours(retail))


def _write_actions(
    sheet,
    decisions: Sequence[Decision],
    products: Sequence[ProductRow],
    priority_index: dict,
) -> None:
    sheet.title = "Actions"
    descriptions = {p.product_id: p.name for p in products}
    by_id = {p.product_id: p for p in products}
    case_packs = {p.product_id: p.case_pack for p in products}

    # `details` keys are rule-specific and optional, so a rule that doesn't
    # measure cover simply leaves those cells blank.
    columns: list[tuple[str, str, Optional[str], int]] = [
        ("SKU", "sku", None, 18),
        ("Description", "description", None, 44),
        ("Action", "action", None, 20),
        # Chinese header to match its contents — the column exists for the
        # people who execute these in the ERP.
        (tr("操作类型", "Operation"), "_zh", None, 24),
        # A viable decision can still be PX (see rules/priority.py) — cli.py
        # filters those out before calling `write_workbook`, so in the real
        # report this column only ever reads P0/P1/P2 and a PX gap lands on
        # the Attention sheet instead. Not a hard guarantee of this function
        # itself: a caller that passes unfiltered decisions (some tests do)
        # will see PX here too.
        ("Priority", "_priority", None, 9),
        # Who asked: the rules, or the boss's list (boss.py) — and what the
        # system had proposed when the boss overrode it.
        (tr("来源", "Source"), "_source", None, 9),
        (tr("系统建议 (pcs)", "System suggested (pcs)"), "system_quantity", _INT, 13),
        (tr("备注", "Note"), "note", None, 36),
        ("Sales Rank", "sales_rank", _INT, 11),
        (tr("销售状态", "Sales status"), "_status", None, 11),
        (tr("需求依据", "Demand basis"), "_basis", None, 11),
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
        # For the live-stream team: set only when the lock leans on a shipment
        # that lands after cover runs out (see rules/lock_cover.py).
        (tr("直播提示", "Live-stream note"), "_listing", None, 44),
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

    # Most urgent first (P0, then P1, then P2), biggest gap first within a
    # tier — that's the order someone works the list in.
    ordered = sorted(
        decisions,
        key=lambda d: (RANK[priority_for_decision(d, priority_index)], -(d.quantity or 0)),
    )
    priority_col = next(i for i, c in enumerate(columns, start=1) if c[1] == "_priority")
    for row_index, decision in enumerate(ordered, start=2):
        for col_index, (_, attr, fmt, _) in enumerate(columns, start=1):
            if attr == "description":
                value = descriptions.get(decision.product_id, "")
            elif attr == "case_pack":
                value = case_packs.get(decision.product_id)
            elif attr == "_zh":
                value = chinese_action(decision)
            elif attr == "_source":
                value = source_name(decision.source)
            elif attr == "_priority":
                value = priority_for_decision(decision, priority_index)
            elif attr == "_review":
                value = "yes" if decision.needs_review else ""
            elif attr == "_listing":
                value = listing_alert_zh(decision)
            elif attr in ("_status", "_basis"):
                product = by_id.get(decision.product_id)
                fn = status_zh if attr == "_status" else basis_zh
                value = fn(product) if product else ""
            elif attr.startswith("detail:"):
                value = decision.details.get(attr.split(":", 1)[1])
            else:
                value = getattr(decision, attr)
            cell = sheet.cell(row=row_index, column=col_index, value=value)
            if fmt:
                cell.number_format = fmt
        _style_priority_cell(sheet.cell(row=row_index, column=priority_col))

    for index, (_, _, _, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    if ordered:
        sheet.auto_filter.ref = (
            f"A1:{get_column_letter(len(columns))}{1 + len(ordered)}"
        )


def _write_attention(
    sheet,
    priorities: Sequence[RegionPriority],
    products: Sequence[ProductRow],
    notes: Optional[dict[tuple[str, str], str]] = None,
) -> None:
    """SKU x region gaps that Actions can't show cleanly, for one of two
    reasons — the Reason column says which:

    * blocked — R1/R2 found a gap but nothing rounded up to even one whole
      case, so there's no decision at all.
    * viable but PX — a decision *was* produced (real cases moved or
      locked), but the region's raw source is too thin to matter even fully
      drained, so it's held out of Actions and reported here instead (see
      rules/priority.py, `needs_attention`).

    Priority here can be P0/P1/P2 *or* PX, independently of which of the two
    reasons above applies — a gap can be blocked without being PX (the raw
    source is thin but not quite under a week's demand), or the reverse.
    """
    sheet.title = "Attention"
    descriptions = {p.product_id: p.name for p in products}

    columns: list[tuple[str, str, Optional[str], int]] = [
        ("SKU", "sku", None, 18),
        ("Description", "description", None, 44),
        ("Region", "region", None, 8),
        ("Type", "type", None, 10),
        ("Priority", "priority", None, 9),
        ("Sales Rank", "sales_rank", _INT, 11),
        ("Gap (pcs)", "gap", _INT, 11),
        ("Gap (cases)", "gap_cases", _INT, 12),
        ("Cover Days", "cover_days", _DEC, 11),
        ("Reason", "reason", None, 40),
        ("Rule", "rule_id", None, 17),
    ]
    for index, (label, _, _, _) in enumerate(columns, start=1):
        _style_header(sheet.cell(row=1, column=index, value=label))

    rows = []
    for rp in attention_rows(priorities):
        description = descriptions.get(rp.product_id, "")
        if rp.transfer_needs_attention:
            assessment = rp.transfer_assessment
            reason = (
                blocked_reason_zh(assessment.blocked_reason)
                if not assessment.viable
                else px_reason_zh(assessment.moving_cases)
            )
            rows.append(
                {
                    "sku": rp.sku,
                    "description": description,
                    "region": rp.region,
                    "type": "Transfer",
                    "priority": rp.transfer_priority,
                    "sales_rank": rp.sales_rank,
                    "gap": assessment.shortfall,
                    "gap_cases": assessment.need_cases,
                    "cover_days": assessment.cover_days,
                    "reason": _with_note(reason, (notes or {}).get((rp.product_id, rp.region))),
                    "rule_id": "R1-retail-cover",
                }
            )
        if rp.lock_needs_attention:
            assessment = rp.lock_assessment
            reason = (
                blocked_reason_zh(assessment.blocked_reason)
                if not assessment.viable
                else px_reason_zh(assessment.locking_cases)
            )
            rows.append(
                {
                    "sku": rp.sku,
                    "description": description,
                    "region": rp.region,
                    "type": "Lock",
                    "priority": rp.lock_priority,
                    "sales_rank": rp.sales_rank,
                    "gap": assessment.gap,
                    "gap_cases": assessment.need_cases,
                    "cover_days": assessment.cover_days,
                    "reason": _with_note(reason, (notes or {}).get((rp.product_id, rp.region))),
                    "rule_id": "R2-lock-cover",
                }
            )

    if not rows:
        sheet.cell(
            row=2,
            column=1,
            value="Nothing to flag — every real gap produced a decision, and none of them were PX.",
        ).font = Font(italic=True)

    ordered = sorted(rows, key=lambda r: (RANK[r["priority"]], -r["gap"]))
    priority_col = next(i for i, c in enumerate(columns, start=1) if c[1] == "priority")
    for row_index, row in enumerate(ordered, start=2):
        for col_index, (_, attr, fmt, _) in enumerate(columns, start=1):
            cell = sheet.cell(row=row_index, column=col_index, value=row.get(attr))
            if fmt:
                cell.number_format = fmt
        _style_priority_cell(sheet.cell(row=row_index, column=priority_col))

    for index, (_, _, _, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    if ordered:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{1 + len(ordered)}"


def _with_note(reason: str, note: Optional[str]) -> str:
    return f"{reason}{tr('；', '; ')}{note}" if note else reason


def _write_hints(
    sheet, hints: Sequence[ReleaseHint], products: Sequence[ProductRow]
) -> None:
    """For a person rather than the ERP: wholesale out (add a production
    order) and suspected delistings (confirm before releasing). Neither is a
    movement on the Actions sheet."""
    descriptions = {p.product_id: p.name for p in products}
    columns: list[tuple[str, str, Optional[str], int]] = [
        (tr("类型", "Type"), "_type", None, 12),
        ("SKU", "sku", None, 18),
        ("Description", "_description", None, 44),
        ("Sales Rank", "sales_rank", _INT, 11),
        ("Region", "_region", None, 12),
        (tr("已锁定 (pcs)", "Locked (pcs)"), "locked", _INT, 13),
        (tr("建议释放 (pcs)", "Suggested release (pcs)"), "suggested_release", _INT, 14),
        (tr("提示", "Hint"), "_text", None, 70),
    ]
    for index, (label, _, _, _) in enumerate(columns, start=1):
        _style_header(sheet.cell(row=1, column=index, value=label))
    if not hints:
        sheet.cell(row=2, column=1, value="Nothing to flag.").font = Font(italic=True)
    for row_index, hint in enumerate(hints, start=2):
        for col_index, (_, attr, fmt, _) in enumerate(columns, start=1):
            if attr == "_type":
                value = hint_type_zh(hint)
            elif attr == "_region":
                value = hint_region_zh(hint)
            elif attr == "_description":
                value = descriptions.get(hint.product_id, "")
            elif attr == "_text":
                value = hint_text_zh(hint)
            else:
                value = getattr(hint, attr)
            cell = sheet.cell(row=row_index, column=col_index, value=value)
            if fmt:
                cell.number_format = fmt
    for index, (_, _, _, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    if hints:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{1 + len(hints)}"


def _write_listing(
    sheet, alerts: Sequence[ListingAlert], products: Sequence[ProductRow]
) -> None:
    """Products whose lock leans on a late shipment, one row per region —
    e-commerce runs out before it lands, so the live-stream listing needs
    adjusting for that window. Best seller first.

    Built from every decision, including PX ones held out of Actions: the
    stockout is just as real there.
    """
    descriptions = {p.product_id: p.name for p in products}
    columns: list[tuple[str, str, Optional[str], int]] = [
        ("SKU", "sku", None, 18),
        ("Description", "_description", None, 44),
        ("Sales Rank", "sales_rank", _INT, 11),
        ("Region", "region", None, 8),
        ("From WH", "_warehouses", None, 20),
        ("Cover Days", "cover_days", _DEC, 11),
        (tr("预计断货日", "Est. stockout"), "stockout_date", None, 13),
        (tr("期货到货日", "Expected arrival"), "arrival_date", None, 13),
        (tr("断货天数", "Stockout days"), "stockout_gap_days", _DEC, 10),
        (tr("晚到期货锁定 (pcs)", "Late expected locked (pcs)"), "quantity", _INT, 16),
        ("Cases", "cases", _INT, 8),
        (tr("直播提示", "Live-stream note"), "_text", None, 60),
    ]
    for index, (label, _, _, _) in enumerate(columns, start=1):
        _style_header(sheet.cell(row=1, column=index, value=label))

    if not alerts:
        sheet.cell(
            row=2,
            column=1,
            value="No lock leans on a late shipment — no listing to adjust.",
        ).font = Font(italic=True)

    for row_index, alert in enumerate(alerts, start=2):
        for col_index, (_, attr, fmt, _) in enumerate(columns, start=1):
            if attr == "_description":
                value = descriptions.get(alert.product_id, "")
            elif attr == "_warehouses":
                value = ", ".join(alert.warehouses)
            elif attr == "_text":
                value = listing_alert_text_zh(alert)
            else:
                value = getattr(alert, attr)
            cell = sheet.cell(row=row_index, column=col_index, value=value)
            if fmt:
                cell.number_format = fmt

    for index, (_, _, _, width) in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    if alerts:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{1 + len(alerts)}"


def _write_products(
    sheet, products: Sequence[ProductRow], warehouses: Sequence[str]
) -> None:
    # Two header rows: metric group on top, warehouse underneath. 44 warehouse
    # columns are unreadable otherwise.
    for index, (label, _, _) in enumerate(_LEAD_COLUMNS, start=1):
        label = tr(label, _LEAD_EN.get(label, label))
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

    widths = [6, 20, 46, 20, 10, 10, 11, 10, 11, 14, 12, 11, 11, 11, 13, 11, 13, 14, 16, 12]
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
    top_n: Union[int, str],
    filter_: dict,
    source: str,
    decisions: int = 0,
    blocked: Optional[dict[str, int]] = None,
    priority_counts: Optional[dict[str, int]] = None,
    listing_alerts: int = 0,
    jewelry_excluded: int = 0,
    day_mode=None,
    status_counts: Optional[dict[str, int]] = None,
    stale_sales: Optional[tuple[int, int, str]] = None,
) -> dict:
    return {
        "Generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Source": source,
        "Products in report": len(products),
        "Requested top N": top_n,
        "Sold in last 7 days": f"{active} of {len(products)}",
        "Rows matching filter (server)": total_available,
        "Jewelry excluded": jewelry_excluded,
        **(
            {
                "Latest day recorded": "yes" if day_mode.latest_recorded else "no — last 2 days used as the latest day",
                "Store rhythm (recent ÷ 7d avg)": round(day_mode.recent_factor, 2),
            }
            if day_mode is not None
            else {}
        ),
        **{f"Sales status — {s}": n for s, n in (status_counts or {}).items()},
        **(
            {
                "⚠ Sales may be stale": (
                    f"{stale_sales[0]}/{stale_sales[1]} products have the same "
                    f"1/2/7/30-day sales as {stale_sales[2]}"
                )
            }
            if stale_sales
            else {}
        ),
        "Warehouses": ", ".join(warehouses),
        "Actions": decisions,
        # Counts only — these rows are deliberately absent from the Actions
        # sheet. The two reasons mean different things, so they stay apart.
        **{
            f"Shortfalls skipped — {reason}": count
            for reason, count in sorted((blocked or {}).items())
        },
        # Urgency breakdown — "Actions" rows already have a lever pulled;
        # "Attention" rows are the ones the Attention sheet lists because R1/R2
        # found nothing viable to draw on. Caller supplies both (see cli.py),
        # keyed the same way `decision_tier_counts`/`attention_tier_counts` do.
        **{
            f"Priority — {label}": count
            for label, count in sorted((priority_counts or {}).items())
        },
        "Listing to adjust (late expected locked)": listing_alerts,
        "Filter": filter_,
    }
