"""Excel export: containers, their SKUs, the arrival calendar, exceptions."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from pfa_tools.core.i18n import tr

_HEAD = Font(bold=True)
_HEAD_FILL = PatternFill("solid", fgColor="EAE7E7")
_LEVEL_FILL = {"busy": PatternFill("solid", fgColor="FCEFC7"), "over": PatternFill("solid", fgColor="F9D2CF")}
_WRAP = Alignment(wrap_text=True, vertical="top")


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list], widths: list[int]):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.font, cell.fill = _HEAD, _HEAD_FILL
    for row in rows:
        ws.append(row)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = _WRAP
    return ws


def _cols(*pairs: tuple[str, str]) -> list[str]:
    """Column headers in the request's language."""
    return [tr(zh, en) for zh, en in pairs]


def _now(o: dict) -> str:
    """Where a lock that left a moved container is now."""
    parts = []
    if o["relocked_to"]:
        parts.append(tr(f"改锁 {o['relocked_quantity']:,.0f} 件到 {o['relocked_to']}",
                        f"relocked {o['relocked_quantity']:,.0f} pcs to {o['relocked_to']}"))
    n = o["now"]
    if n:
        stock = n["locked"] - n["locked_transit"]
        line = tr(f"订单 {n['status']}：订 {n['ordered']:,.0f}，已锁 {n['locked']:,.0f}"
                  f"（现货 {stock:,.0f} / 在途 {n['locked_transit']:,.0f}）",
                  f"order {n['status']}: ordered {n['ordered']:,.0f}, locked {n['locked']:,.0f}"
                  f" (stock {stock:,.0f} / in transit {n['locked_transit']:,.0f})")
        if n["locked"] < n["ordered"]:
            line += tr(f"，还缺 {n['ordered'] - n['locked']:,.0f}", f", {n['ordered'] - n['locked']:,.0f} short")
        parts.append(line)
    else:
        parts.append(tr("原仓查不到这个 SKU 的锁（订单可能已发货或取消）",
                        "no lock for this SKU at the old warehouse (the order may have shipped or been canceled)"))
    return tr("否；", "No; ") + tr("；", "; ").join(parts)


def workbook(result: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    rows = result["containers"]
    _sheet(wb, tr("在途柜", "Containers"), _cols(
        ("柜号", "Container"), ("运输单", "Transport order"), ("装柜单", "Loading order"), ("备注", "Note"),
        ("目的仓", "Warehouse"), ("目的港", "Destination port"), ("状态", "Status"), ("起运", "Departed"), ("ETA", "ETA"),
        ("预计到仓", "Expected arrival"), ("还剩天数", "Days left"), ("SKU 数", "SKUs"), ("箱数", "Cases"),
        ("件数", "Pieces"), ("已收件数", "Received"), ("已锁件数", "Locked"), ("异常", "Exceptions"),
    ), [
        [r["container"] or "—", r["shipment"], r["loading_order"], r["note"], r["warehouse"], r["destination"],
         r["status_name"] + (tr("（陈旧）", " (stale)") if r["stale"] else ""), r["departure"], r["eta"], r["arrive"], r["days_left"],
         r["sku_count"], r["cases"], r["pieces"], r["pieces_received"], r["locked"],
         tr("、", ", ").join(result["groups"][g] for g in r["issues"])]
        for r in rows
    ], [14, 18, 16, 22, 12, 12, 14, 11, 11, 11, 8, 7, 9, 10, 10, 10, 24])

    _sheet(wb, tr("柜内明细", "Contents"), _cols(
        ("柜号", "Container"), ("运输单", "Transport order"), ("目的仓", "Warehouse"), ("预计到仓", "Expected arrival"),
        ("SKU", "SKU"), ("品名", "Name"), ("箱数", "Cases"), ("装箱数", "Case pack"), ("件数", "Pieces"),
        ("已收", "Received"), ("已锁", "Locked"), ("关联订单", "Related order"),
    ), [
        [r["container"] or r["key"], r["shipment"], r["warehouse"], r["arrive"], l["item"], l["name"], l["cases"],
         l["case_pack"], l["pieces"], l["received"], l["locked"], l["related_order"]]
        for r in rows for l in r["lines"]
    ], [14, 18, 12, 11, 12, 40, 8, 8, 10, 10, 10, 12])

    cal = result["calendar"]
    if cal:
        ws = _sheet(wb, tr("到柜日历", "Arrival calendar"), _cols(("日期", "Date"), ("星期", "Weekday")) + [
            c["warehouse"] + tr(" 到/能卸/积压", " arriving/capacity/backlog") for c in cal
        ], [
            [d["day"], result["weekdays"][d["day"].weekday()]]
            + [f"{len(c['days'][i]['arriving'])} / {c['days'][i]['capacity']} / {c['days'][i]['backlog']}" for c in cal]
            for i, d in enumerate(cal[0]["days"])
        ], [11, 6] + [22] * len(cal))
        for i in range(len(cal[0]["days"])):
            for j, c in enumerate(cal):
                fill = _LEVEL_FILL.get(c["days"][i]["level"])
                if fill:
                    ws.cell(row=i + 2, column=j + 3).fill = fill

    side = {"from": tr("原仓订单", "Old warehouse"), "to": tr("新仓订单", "New warehouse"),
            "other": tr("其他仓订单", "Other warehouse")}
    move_rows = []
    for m in result["moves"]:
        head = [m["at"].astimezone().strftime("%Y-%m-%d %H:%M"), m["operator"], m["container"] or m["key"], m["shipment"],
                m["loading_order"], m["from_warehouse"] or tr("原仓未知", "old warehouse unknown"), m["to_warehouse"] or m["warehouse_now"],
                m["status_name"], m["eta"], sum(l["pieces"] for l in m["lines"])]
        if not m["orders"]:
            move_rows.append(head + ["", "", "", "", "", "", "", "", ""])
        for o in m["orders"]:
            corp = o["corp"] + (tr(f"（外部 {o['external_corp']}）", f" (external {o['external_corp']})") if o["external_corp"] else "")
            move_rows.append(head + [side[o["side"]], o["warehouse"], o["order_number"], corp, o["customer"], o["item"],
                                     o["quantity"], o["ship_date"], tr("是", "Yes") if o["still_locked"] else _now(o)])

    _sheet(wb, tr("调仓", "Moves"), _cols(
        ("改仓时间", "Moved at"), ("改仓人", "Moved by"), ("柜号", "Container"), ("运输单", "Transport order"),
        ("装柜单", "Loading order"), ("原仓", "Old warehouse"), ("新仓", "New warehouse"), ("当前状态", "Status now"),
        ("ETA", "ETA"), ("柜内件数", "Pieces"), ("订单归属", "Order side"), ("订单所在仓", "Order warehouse"),
        ("订单", "Order"), ("订单公司", "Order company"), ("客户", "Customer"), ("SKU", "SKU"), ("锁定件数", "Locked pcs"),
        ("Ship Date", "Ship Date"), ("仍锁在本柜", "Still locked here"),
    ), move_rows, [16, 10, 14, 18, 14, 12, 12, 12, 11, 10, 11, 12, 10, 26, 24, 12, 10, 11, 20])

    severity = {"high": tr("高", "High"), "medium": tr("中", "Medium"), "low": tr("低", "Low")}
    _sheet(wb, tr("异常", "Exceptions"), _cols(
        ("类别", "Group"), ("严重度", "Severity"), ("柜", "Container"), ("目的仓", "Warehouse"), ("问题", "Issue"),
        ("说明", "Detail"),
    ), [
        [result["groups"][i["group"]], severity[i["severity"]], i["key"],
         i["warehouse"], i["title"], i["detail"]]
        for i in result["issues"]
    ], [16, 7, 16, 12, 36, 50])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
