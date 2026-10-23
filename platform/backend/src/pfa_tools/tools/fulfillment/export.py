"""Excel exports: one for the warehouse, one for sales (order numbers only)."""

import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEAD = Font(bold=True)
_HEAD_FILL = PatternFill("solid", fgColor="EAE7E7")
_RED = Font(color="B42318")
_GREY = Font(color="9A9693")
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


def _info(wb: Workbook, result: dict, title: str) -> None:
    ws = wb.active
    ws.title = "说明"
    run, s = result["run"], result["summary"]
    lines = [
        (title, ""),
        ("仓库", run["warehouse"]),
        ("拉取时间", run["pulled_at"][:16].replace("T", " ")),
        ("订单范围", f"Confirmed，预计发货日 ≤ 今天 + {result['window_days']} 天（含已逾期），共 {s['orders']} 单"),
        ("现货可发", f"A 现货已锁足 {s['A']} 单；B 补锁后可发 {s['B']} 单"),
        ("等柜子", f"C {s['C']} 单：已到柜可整单 {s['ready']}，部分已到 {s['partial']}，所需柜都未到 {s['waiting']}"),
        ("窗口外已锁足", f"{s.get('later_locked', 0)} 单：预计发货日在窗口之后，但每行都已锁足现货"),
        ("已到柜判断", "按粘贴的已到柜清单" if result["arrived"]["mode"] == "list" else f"没有粘贴清单：ETA 已过或在今天之后 {result['arrived']['grace_days']} 天内、还没收货"),
        ("性质", "建议，仅供参考"),
    ]
    for row in lines:
        ws.append(list(row))
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 80


def _status(o: dict) -> str:
    return "待审核" if o.get("wait_audit") else "已确认"


def _cases(o: dict):
    return o.get("cases") if o.get("cases_complete", True) else f"{o.get('cases'):,.2f}+（有 SKU 无箱规）"


def _skus(o: dict) -> str:
    return "\n".join(
        f"{i['item']} {i['quantity']:,.0f} 件" + (f" / {i['cases']:g} 箱" if i.get("cases") is not None else "")
        for i in o.get("items") or []
    )


def _item_rows(orders: list[dict], extra) -> list[list]:
    return [[
        o["number"], o["agent_no"], o["po_number"], o["ship_date"], o["customer"],
        i["item"], i["name"], i["quantity"], i["case_pack"] or None, i["cases"], *extra(o, i),
    ] for o in orders for i in o.get("items") or []]


_ITEM_HEAD = ["SO#", "Agent No.", "PO#", "Ship Date", "客户", "Item", "品名", "件数", "箱规", "箱数"]
_ITEM_WIDTHS = [10, 10, 14, 12, 28, 12, 40, 9, 7, 8]


def warehouse_workbook(result: dict) -> bytes:
    wb = Workbook()
    _info(wb, result, "仓库履约建议")
    _sheet(wb, "现货可履约", [
        "分类", "订单状态", "SO#", "Agent No.", "PO#", "Ship Date", "Cancel Date", "逾期天数", "客户", "销售", "件数", "箱数", "托盘",
        "SKU（件 / 箱）", "备注",
    ], [[
        o["tier"] + ("（需先补锁）" if o["needs_lock"] else ""), _status(o), o["number"], o["agent_no"], o["po_number"], o["ship_date"],
        o["cancel_date"], o["overdue_days"] or "", o["customer"], o["rep"], o["pieces"], _cases(o), o["pallets"], _skus(o),
        "；".join(x for x in (
            "已过取消日，先和客户确认" if o["past_cancel"] else "", o.get("lock_note") or "",
        ) if x),
    ] for o in result["ready_now"]], [14, 10, 10, 10, 14, 12, 12, 9, 30, 12, 10, 8, 8, 30, 26])
    _sheet(wb, "现货可履约明细", _ITEM_HEAD + ["已锁现货", "需补锁"], _item_rows(
        result["ready_now"], lambda o, i: [i.get("lock_on_hand"), i.get("from_free") or None],
    ), _ITEM_WIDTHS + [9, 8])

    ws = _sheet(wb, "提柜顺序", [
        "顺序", "柜号", "装柜单号", "ETA", "到港日期", "依赖订单数", "其中逾期", "涉及客户", "新增可履约", "累计可履约",
        "关联订单（Ship / Cancel / SO# / @Agent / PO# / 客户）", "已过取消日",
    ], [[
        p["seq"] or "—", p["container"], p["loading_order"], p["eta"], p["arrived_on"], p["orders"], p["overdue"],
        "\n".join(f"{c['name']}（{c['orders']}单 / 最早 {(c['earliest_ship'] or '')[5:].replace('-', '/')}）" for c in p["customers"]),
        p["new_ready_count"], p["cumulative"], "\n".join(p["order_lines"]),
        ("、".join(p["past_cancel"]) + " 先和客户确认") if p["past_cancel"] else "",
    ] for p in result["pickup"]], [6, 14, 16, 11, 11, 9, 8, 34, 9, 9, 60, 18])
    for i, p in enumerate(result["pickup"], start=2):
        if p["kind"] != "pick":
            for cell in ws[i]:
                cell.font = _GREY
        elif p["eta_passed"]:
            ws.cell(i, 4).font = _RED

    gap_rows = []
    for o in result["c_orders"]:
        if o["status"] == "ready":
            continue
        for l in o["lines"]:
            gap_rows.append([
                o["status_zh"], _status(o), o["number"], o["agent_no"], o["po_number"], o["ship_date"], o["customer"], l["item"], l["name"],
                l["remaining"], l["locked"], l["state_zh"], "、".join(l["containers"]),
                "、".join(f"{a['container']}（未锁 {a['unlocked']:,.0f}）" for a in l["alternatives"]),
                "异常在途：" + "、".join(l["stale"]) if l["stale"] else "",
            ])
    _sheet(wb, "缺口与异常", [
        "到柜情况", "订单状态", "SO#", "Agent No.", "PO#", "Ship Date", "客户", "Item", "品名", "仍缺", "锁在途", "原因", "锁定的柜",
        "替代柜（改锁建议，先在系统确认）", "备注",
    ], gap_rows, [18, 10, 10, 10, 14, 12, 26, 12, 34, 9, 9, 14, 32, 36, 26])
    _later_sheet(wb, result)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _later_sheet(wb: Workbook, result: dict) -> None:
    """Orders shipping after the window, every line already locked on hand."""
    _sheet(wb, "窗口外已锁足", [
        "SO#", "Agent No.", "PO#", "Ship Date", "Cancel Date", "客户", "销售", "件数", "箱数", "托盘", "SKU（件 / 箱）",
    ], [[
        o["number"], o["agent_no"], o["po_number"], o["ship_date"], o["cancel_date"], o["customer"], o["rep"],
        o["pieces"], _cases(o), o["pallets"], _skus(o),
    ] for o in result.get("later_locked") or []], [10, 10, 14, 12, 12, 30, 12, 10, 8, 8, 34])


def sales_workbook(result: dict) -> bytes:
    """Per sales rep: the orders that can ship (now, or once their containers
    are picked up). Order numbers only."""
    wb = Workbook()
    _info(wb, result, "可发货订单（给销售）")
    rows = []
    for o in result["ready_now"]:
        rows.append((o, "现货可发" + ("（需先补锁）" if o["needs_lock"] else "")))
    for o in result["c_orders"]:
        if o["status"] == "ready":
            rows.append((o, "提柜后可发"))
    by_rep = defaultdict(list)
    for o, what in rows:
        by_rep[o["rep"] or "（无销售）"].append((o, what))
    out = []
    for rep in sorted(by_rep):
        for o, what in sorted(by_rep[rep], key=lambda x: (0 if x[0]["overdue_days"] else 1, x[0]["ship_date"] or "")):
            out.append([
                rep, "已逾期" if o["overdue_days"] else "即将到期", o["number"], o["agent_no"], o["po_number"],
                o["ship_date"], _status(o), what,
            ])
    _sheet(wb, "按销售", ["销售", "分组", "SO#", "Agent No.", "PO#", "Ship Date", "订单状态", "状态"], out, [14, 10, 10, 10, 14, 12, 10, 18])
    _later_sheet(wb, result)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
