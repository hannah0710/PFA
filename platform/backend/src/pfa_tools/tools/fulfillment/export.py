"""Excel exports: one for the warehouse, one for sales (order numbers only)."""

import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from pfa_tools.core.i18n import tr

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


def _cols(*pairs: tuple[str, str]) -> list[str]:
    """Column headers in the request's language."""
    return [tr(zh, en) for zh, en in pairs]


def _info(wb: Workbook, result: dict, title: str) -> None:
    ws = wb.active
    ws.title = tr("说明", "About")
    run, s = result["run"], result["summary"]
    w, grace = result["window_days"], result["arrived"]["grace_days"]
    lines = [
        (title, ""),
        (tr("仓库", "Warehouse"), run["warehouse"]),
        (tr("拉取时间", "Pulled at"), run["pulled_at"][:16].replace("T", " ")),
        (tr("订单范围", "Orders"), tr(f"Confirmed，预计发货日 ≤ 今天 + {w} 天（含已逾期），共 {s['orders']} 单",
                                       f"Confirmed, ship date ≤ today + {w} days (overdue included), {s['orders']} orders")),
        (tr("现货可发", "Ship from stock"), tr(f"A 现货已锁足 {s['A']} 单；B 补锁后可发 {s['B']} 单",
                                              f"A fully locked on hand: {s['A']}; B can ship once locked: {s['B']}")),
        (tr("等柜子", "Waiting on containers"), tr(
            f"C {s['C']} 单：已到柜可整单 {s['ready']}，部分已到 {s['partial']}，所需柜都未到 {s['waiting']}",
            f"C {s['C']} orders: whole order arrived {s['ready']}, partly arrived {s['partial']}, none arrived {s['waiting']}")),
        (tr("窗口外已锁足", "Locked, beyond window"), tr(
            f"{s.get('later_locked', 0)} 单：预计发货日在窗口之后，但每行都已锁足现货",
            f"{s.get('later_locked', 0)} orders shipping after the window with every line locked on hand")),
        (tr("已到柜判断", "Arrived means"), tr("按粘贴的已到柜清单", "As in the pasted arrived list")
         if result["arrived"]["mode"] == "list" else tr(f"没有粘贴清单：ETA 已过或在今天之后 {grace} 天内、还没收货",
                                                       f"No list pasted: past ETA or due within {grace} days, not yet received")),
        (tr("性质", "Nature"), tr("建议，仅供参考", "Suggestions, for reference only")),
    ]
    for row in lines:
        ws.append(list(row))
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 80


def _status(o: dict) -> str:
    return tr("待审核", "Wait Auditing") if o.get("wait_audit") else tr("已确认", "Confirmed")


def _cases(o: dict):
    return o.get("cases") if o.get("cases_complete", True) else f"{o.get('cases'):,.2f}+" + tr("（有 SKU 无箱规）", " (some SKUs lack a case pack)")


def _skus(o: dict) -> str:
    return "\n".join(
        f"{i['item']} {i['quantity']:,.0f} " + tr("件", "pcs") + (f" / {i['cases']:g} " + tr("箱", "cases") if i.get("cases") is not None else "")
        for i in o.get("items") or []
    )


def _item_rows(orders: list[dict], extra) -> list[list]:
    return [[
        o["number"], o["agent_no"], o["po_number"], o["ship_date"], o["customer"],
        i["item"], i["name"], i["quantity"], i["case_pack"] or None, i["cases"], *extra(o, i),
    ] for o in orders for i in o.get("items") or []]


def _item_head() -> list[str]:
    return _cols(("SO#", "SO#"), ("Agent No.", "Agent No."), ("PO#", "PO#"), ("Ship Date", "Ship Date"), ("客户", "Customer"),
                 ("Item", "Item"), ("品名", "Name"), ("件数", "Pieces"), ("箱规", "Case pack"), ("箱数", "Cases"))


_ITEM_WIDTHS = [10, 10, 14, 12, 28, 12, 40, 9, 7, 8]


def warehouse_workbook(result: dict) -> bytes:
    wb = Workbook()
    _info(wb, result, tr("仓库履约建议", "Fulfillment suggestions (warehouse)"))
    _sheet(wb, tr("现货可履约", "Ship from stock"), _cols(
        ("分类", "Tier"), ("订单状态", "Order status"), ("SO#", "SO#"), ("Agent No.", "Agent No."), ("PO#", "PO#"),
        ("Ship Date", "Ship Date"), ("Cancel Date", "Cancel Date"), ("逾期天数", "Days overdue"), ("客户", "Customer"),
        ("销售", "Sales rep"), ("件数", "Pieces"), ("箱数", "Cases"), ("托盘", "Pallets"), ("SKU（件 / 箱）", "SKUs (pcs / cases)"),
        ("备注", "Note"),
    ), [[
        o["tier"] + (tr("（需先补锁）", " (lock first)") if o["needs_lock"] else ""), _status(o), o["number"], o["agent_no"], o["po_number"], o["ship_date"],
        o["cancel_date"], o["overdue_days"] or "", o["customer"], o["rep"], o["pieces"], _cases(o), o["pallets"], _skus(o),
        tr("；", "; ").join(x for x in (
            tr("已过取消日，先和客户确认", "Past cancel date; confirm with the customer first") if o["past_cancel"] else "",
            o.get("lock_note") or "",
        ) if x),
    ] for o in result["ready_now"]], [14, 10, 10, 10, 14, 12, 12, 9, 30, 12, 10, 8, 8, 30, 26])
    _sheet(wb, tr("现货可履约明细", "Ship from stock, lines"), _item_head() + _cols(("已锁现货", "Locked on hand"), ("需补锁", "To lock")), _item_rows(
        result["ready_now"], lambda o, i: [i.get("lock_on_hand"), i.get("from_free") or None],
    ), _ITEM_WIDTHS + [9, 8])

    ws = _sheet(wb, tr("提柜顺序", "Pickup order"), _cols(
        ("顺序", "Seq"), ("柜号", "Container"), ("装柜单号", "Loading order"), ("ETA", "ETA"), ("到港日期", "Arrived"),
        ("依赖订单数", "Orders waiting"), ("其中逾期", "Overdue"), ("涉及客户", "Customers"), ("新增可履约", "Newly shippable"),
        ("累计可履约", "Shippable so far"), ("关联订单（Ship / Cancel / SO# / @Agent / PO# / 客户）", "Orders (Ship / Cancel / SO# / @Agent / PO# / customer)"),
        ("已过取消日", "Past cancel date"),
    ), [[
        p["seq"] or "—", p["container"], p["loading_order"], p["eta"], p["arrived_on"], p["orders"], p["overdue"],
        "\n".join(c["name"] + tr(f"（{c['orders']}单 / 最早 {(c['earliest_ship'] or '')[5:].replace('-', '/')}）",
                                 f" ({c['orders']} orders / earliest {(c['earliest_ship'] or '')[5:].replace('-', '/')})")
                  for c in p["customers"]),
        p["new_ready_count"], p["cumulative"], "\n".join(p["order_lines"]),
        (tr("、", ", ").join(p["past_cancel"]) + tr(" 先和客户确认", ": confirm with the customer first")) if p["past_cancel"] else "",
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
                l["remaining"], l["locked"], l["state_zh"], tr("、", ", ").join(l["containers"]),
                tr("、", ", ").join(a["container"] + tr(f"（未锁 {a['unlocked']:,.0f}）", f" ({a['unlocked']:,.0f} unlocked)")
                                   for a in l["alternatives"]),
                tr("异常在途：", "Stale in transit: ") + tr("、", ", ").join(l["stale"]) if l["stale"] else "",
            ])
    _sheet(wb, tr("缺口与异常", "Gaps & anomalies"), _cols(
        ("到柜情况", "Arrival"), ("订单状态", "Order status"), ("SO#", "SO#"), ("Agent No.", "Agent No."), ("PO#", "PO#"),
        ("Ship Date", "Ship Date"), ("客户", "Customer"), ("Item", "Item"), ("品名", "Name"), ("仍缺", "Still short"),
        ("锁在途", "Locked in transit"), ("原因", "Reason"), ("锁定的柜", "Locked containers"),
        ("替代柜（改锁建议，先在系统确认）", "Alternative containers (relock suggestion; confirm in the system first)"), ("备注", "Note"),
    ), gap_rows, [18, 10, 10, 10, 14, 12, 26, 12, 34, 9, 9, 14, 32, 36, 26])
    _later_sheet(wb, result)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _later_sheet(wb: Workbook, result: dict) -> None:
    """Orders shipping after the window, every line already locked on hand."""
    _sheet(wb, tr("窗口外已锁足", "Locked, beyond window"), _cols(
        ("SO#", "SO#"), ("Agent No.", "Agent No."), ("PO#", "PO#"), ("Ship Date", "Ship Date"), ("Cancel Date", "Cancel Date"),
        ("客户", "Customer"), ("销售", "Sales rep"), ("件数", "Pieces"), ("箱数", "Cases"), ("托盘", "Pallets"),
        ("SKU（件 / 箱）", "SKUs (pcs / cases)"),
    ), [[
        o["number"], o["agent_no"], o["po_number"], o["ship_date"], o["cancel_date"], o["customer"], o["rep"],
        o["pieces"], _cases(o), o["pallets"], _skus(o),
    ] for o in result.get("later_locked") or []], [10, 10, 14, 12, 12, 30, 12, 10, 8, 8, 34])


def sales_workbook(result: dict) -> bytes:
    """Per sales rep: the orders that can ship (now, or once their containers
    are picked up). Order numbers only."""
    wb = Workbook()
    _info(wb, result, tr("可发货订单（给销售）", "Orders that can ship (for sales)"))
    rows = []
    for o in result["ready_now"]:
        rows.append((o, tr("现货可发", "Ship from stock") + (tr("（需先补锁）", " (lock first)") if o["needs_lock"] else "")))
    for o in result["c_orders"]:
        if o["status"] == "ready":
            rows.append((o, tr("提柜后可发", "Ships after pickup")))
    by_rep = defaultdict(list)
    for o, what in rows:
        by_rep[o["rep"] or tr("（无销售）", "(no rep)")].append((o, what))
    out = []
    for rep in sorted(by_rep):
        for o, what in sorted(by_rep[rep], key=lambda x: (0 if x[0]["overdue_days"] else 1, x[0]["ship_date"] or "")):
            out.append([
                rep, tr("已逾期", "Overdue") if o["overdue_days"] else tr("即将到期", "Due soon"), o["number"], o["agent_no"], o["po_number"],
                o["ship_date"], _status(o), what,
            ])
    _sheet(wb, tr("按销售", "By rep"), _cols(
        ("销售", "Sales rep"), ("分组", "Group"), ("SO#", "SO#"), ("Agent No.", "Agent No."), ("PO#", "PO#"),
        ("Ship Date", "Ship Date"), ("订单状态", "Order status"), ("状态", "Status"),
    ), out, [14, 10, 10, 10, 14, 12, 10, 18])
    _later_sheet(wb, result)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
