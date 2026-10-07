"""The Excel list of SKUs whose watched price changed."""

from datetime import datetime
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from price_watch.config import BASELINE_RECENT_DAYS, TIER_NAMES, WATCH_TIER
from price_watch.diff import Change, Diff
from price_watch.store import Run, SkuPrice

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_UP_FONT = Font(color="C00000")
_DOWN_FONT = Font(color="007A33")
_PRICE_FORMAT = "0.00##"
_PCT_FORMAT = "+0.0%;-0.0%;0.0%"

TIER = TIER_NAMES[WATCH_TIER]


def _edited(update_time: Optional[str]) -> str:
    if not update_time:
        return ""
    try:
        # The portal stamps edits in its own +08:00; show them in local time.
        return datetime.fromisoformat(update_time).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return update_time


def _sheet(wb: Workbook, title: str, headers: list[str], widths: list[int]):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for index, width in enumerate(widths, start=1):
        cell = ws.cell(row=1, column=index)
        cell.fill, cell.font = _HEADER_FILL, _HEADER_FONT
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.freeze_panes = "A2"
    return ws


def _finish(ws) -> None:
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions


def _identity(item: SkuPrice) -> list:
    return [item.sku, item.english_name or item.name, item.category, item.currency]


def _who(item: SkuPrice, operators: dict[str, str]) -> str:
    return operators.get(item.operator_id or "", "")


def _price(value) -> Optional[float]:
    return float(value) if value is not None else None


def _format(ws, price_columns: list[int], pct_column: Optional[int] = None) -> None:
    for row in ws.iter_rows(min_row=2):
        for column in price_columns:
            row[column - 1].number_format = _PRICE_FORMAT
        if pct_column:
            cell = row[pct_column - 1]
            cell.number_format = _PCT_FORMAT
            if isinstance(cell.value, (int, float)) and cell.value:
                cell.font = _UP_FONT if cell.value > 0 else _DOWN_FONT


def _changed_sheet(wb: Workbook, changes: list[Change], operators: dict[str, str]) -> None:
    ws = _sheet(
        wb,
        f"{TIER}价变动",
        ["SKU", "品名", "类别", "币种", "旧价", "新价", "差额", "涨跌幅", "修改时间", "修改人"],
        [12, 52, 18, 6, 10, 10, 10, 10, 18, 16],
    )
    for change in changes:
        ws.append(
            _identity(change.sku)
            + [
                _price(change.old),
                _price(change.new),
                _price(change.delta),
                change.pct,
                _edited(change.sku.update_time),
                _who(change.sku, operators),
            ]
        )
    _format(ws, [5, 6, 7], pct_column=8)
    _finish(ws)


def _set_cleared_sheet(
    wb: Workbook, newly_set: list[Change], cleared: list[Change], operators: dict[str, str]
) -> None:
    ws = _sheet(
        wb,
        "新设或清空",
        ["类型", "SKU", "品名", "类别", "币种", "旧价", "新价", "修改时间", "修改人"],
        [10, 12, 52, 18, 6, 10, 10, 18, 16],
    )
    for label, changes in (("新设价格", newly_set), ("价格清空", cleared)):
        for change in changes:
            ws.append(
                [label]
                + _identity(change.sku)
                + [
                    _price(change.old),
                    _price(change.new),
                    _edited(change.sku.update_time),
                    _who(change.sku, operators),
                ]
            )
    _format(ws, [6, 7])
    _finish(ws)


def _added_removed_sheet(wb: Workbook, added: list[SkuPrice], removed: list[SkuPrice]) -> None:
    ws = _sheet(
        wb,
        "新增或下架SKU",
        ["类型", "SKU", "品名", "类别", "币种", f"{TIER}价"],
        [10, 12, 52, 18, 6, 10],
    )
    for label, items in (("新增", added), ("下架", removed)):
        for item in items:
            ws.append([label] + _identity(item) + [item.price or None])
    _format(ws, [6])
    _finish(ws)


def _recent_sheet(wb: Workbook, recent: list[SkuPrice], operators: dict[str, str]) -> None:
    ws = _sheet(
        wb,
        f"近{BASELINE_RECENT_DAYS}天改过价",
        ["SKU", "品名", "类别", "币种", f"当前{TIER}价", "修改时间", "修改人"],
        [12, 52, 18, 6, 12, 18, 16],
    )
    for item in recent:
        ws.append(
            _identity(item)
            + [item.price, _edited(item.update_time), _who(item, operators)]
        )
    _format(ws, [5])
    _finish(ws)


def write_report(
    path: Path,
    new_run: Run,
    old_run: Optional[Run],
    diff: Optional[Diff],
    operators: dict[str, str],
    recent: Optional[list[SkuPrice]] = None,
) -> Path:
    """Write the workbook. `diff` is None on a baseline run (nothing earlier
    to compare against), in which case `recent` fills in instead."""
    wb = Workbook()
    summary = wb.active
    summary.title = "说明"
    summary.column_dimensions["A"].width = 22
    summary.column_dimensions["B"].width = 60

    lines: list[tuple[str, object]] = [
        ("监控口径", f"{TIER}档 箱价（casePrice）"),
        ("本次快照", f"#{new_run.run_id}  {new_run.pulled_at}  共 {new_run.product_count} 个产品"),
    ]
    if diff is None or old_run is None:
        lines += [
            ("对比基准", "无 — 这是第一次留档，仅建立基线"),
            (f"近{BASELINE_RECENT_DAYS}天改过{TIER}价", len(recent or [])),
            ("说明", "该清单按门户自带的修改时间列出，没有旧价可比；下次运行起才有新旧对比。"),
        ]
        _recent_sheet(wb, recent or [], operators)
    else:
        lines += [
            ("对比基准", f"#{old_run.run_id}  {old_run.pulled_at}  共 {old_run.product_count} 个产品"),
            (f"{TIER}价变动", len(diff.changed)),
            ("其中涨价", sum(1 for c in diff.changed if (c.delta or 0) > 0)),
            ("其中降价", sum(1 for c in diff.changed if (c.delta or 0) < 0)),
            ("新设价格", len(diff.newly_set)),
            ("价格清空", len(diff.cleared)),
            ("新增 SKU", len(diff.added)),
            ("下架 SKU", len(diff.removed)),
        ]
        if diff.is_empty:
            lines.append(("结论", "无变动"))
        _changed_sheet(wb, diff.changed, operators)
        _set_cleared_sheet(wb, diff.newly_set, diff.cleared, operators)
        _added_removed_sheet(wb, diff.added, diff.removed)

    for label, value in lines:
        summary.append([label, value])
        summary.cell(row=summary.max_row, column=1).font = Font(bold=True)

    # Lead with the list people open the file for.
    if len(wb.sheetnames) > 1:
        wb.move_sheet(summary, offset=len(wb.sheetnames) - 1)
        wb.active = 0

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
