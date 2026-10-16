"""Excel export: containers, their SKUs, the arrival calendar, exceptions."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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


def _now(o: dict) -> str:
    """Where a lock that left a moved container is now."""
    parts = []
    if o["relocked_to"]:
        parts.append(f"改锁 {o['relocked_quantity']:,.0f} 件到 {o['relocked_to']}")
    n = o["now"]
    if n:
        line = (f"订单 {n['status']}：订 {n['ordered']:,.0f}，已锁 {n['locked']:,.0f}"
                f"（现货 {n['locked'] - n['locked_transit']:,.0f} / 在途 {n['locked_transit']:,.0f}）")
        if n["locked"] < n["ordered"]:
            line += f"，还缺 {n['ordered'] - n['locked']:,.0f}"
        parts.append(line)
    else:
        parts.append("原仓查不到这个 SKU 的锁（订单可能已发货或取消）")
    return "否；" + "；".join(parts)


def workbook(result: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    rows = result["containers"]
    _sheet(wb, "在途柜", [
        "柜号", "运输单", "装柜单", "备注", "目的仓", "目的港", "状态", "起运", "ETA", "预计到仓", "还剩天数",
        "SKU 数", "箱数", "件数", "已收件数", "已锁件数", "异常",
    ], [
        [r["container"] or "—", r["shipment"], r["loading_order"], r["note"], r["warehouse"], r["destination"],
         r["status_name"] + ("（陈旧）" if r["stale"] else ""), r["departure"], r["eta"], r["arrive"], r["days_left"],
         r["sku_count"], r["cases"], r["pieces"], r["pieces_received"], r["locked"],
         "、".join(result["groups"][g] for g in r["issues"])]
        for r in rows
    ], [14, 18, 16, 22, 12, 12, 14, 11, 11, 11, 8, 7, 9, 10, 10, 10, 24])

    _sheet(wb, "柜内明细", ["柜号", "运输单", "目的仓", "预计到仓", "SKU", "品名", "箱数", "装箱数", "件数", "已收", "已锁", "关联订单"], [
        [r["container"] or r["key"], r["shipment"], r["warehouse"], r["arrive"], l["item"], l["name"], l["cases"],
         l["case_pack"], l["pieces"], l["received"], l["locked"], l["related_order"]]
        for r in rows for l in r["lines"]
    ], [14, 18, 12, 11, 12, 40, 8, 8, 10, 10, 10, 12])

    cal = result["calendar"]
    if cal:
        ws = _sheet(wb, "到柜日历", ["日期", "星期"] + [f"{c['warehouse']} 到/能卸/积压" for c in cal], [
            [d["day"], result["weekdays"][d["day"].weekday()]]
            + [f"{len(c['days'][i]['arriving'])} / {c['days'][i]['capacity']} / {c['days'][i]['backlog']}" for c in cal]
            for i, d in enumerate(cal[0]["days"])
        ], [11, 6] + [22] * len(cal))
        for i in range(len(cal[0]["days"])):
            for j, c in enumerate(cal):
                fill = _LEVEL_FILL.get(c["days"][i]["level"])
                if fill:
                    ws.cell(row=i + 2, column=j + 3).fill = fill

    side = {"from": "原仓订单", "to": "新仓订单", "other": "其他仓订单"}
    move_rows = []
    for m in result["moves"]:
        head = [m["at"].astimezone().strftime("%Y-%m-%d %H:%M"), m["operator"], m["container"] or m["key"], m["shipment"],
                m["loading_order"], m["from_warehouse"] or "原仓未知", m["to_warehouse"] or m["warehouse_now"],
                m["status_name"], m["eta"], sum(l["pieces"] for l in m["lines"])]
        if not m["orders"]:
            move_rows.append(head + ["", "", "", "", "", "", "", "", ""])
        for o in m["orders"]:
            corp = o["corp"] + (f"（外部 {o['external_corp']}）" if o["external_corp"] else "")
            move_rows.append(head + [side[o["side"]], o["warehouse"], o["order_number"], corp, o["customer"], o["item"],
                                     o["quantity"], o["ship_date"], "是" if o["still_locked"] else _now(o)])

    _sheet(wb, "调仓", [
        "改仓时间", "改仓人", "柜号", "运输单", "装柜单", "原仓", "新仓", "当前状态", "ETA", "柜内件数",
        "订单归属", "订单所在仓", "订单", "订单公司", "客户", "SKU", "锁定件数", "Ship Date", "仍锁在本柜",
    ], move_rows, [16, 10, 14, 18, 14, 12, 12, 12, 11, 10, 11, 12, 10, 26, 24, 12, 10, 11, 20])

    _sheet(wb, "异常", ["类别", "严重度", "柜", "目的仓", "问题", "说明"], [
        [result["groups"][i["group"]], {"high": "高", "medium": "中", "low": "低"}[i["severity"]], i["key"],
         i["warehouse"], i["title"], i["detail"]]
        for i in result["issues"]
    ], [16, 7, 16, 12, 36, 50])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
