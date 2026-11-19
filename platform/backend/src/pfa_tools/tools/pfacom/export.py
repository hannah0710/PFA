"""Excel export: the range's orders, customers, by-week numbers, and the
orders waiting on someone."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from pfa_tools.core.i18n import tr

_HEAD = Font(bold=True)
_HEAD_FILL = PatternFill("solid", fgColor="EAE7E7")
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


def _orders(wb: Workbook, title: str, result: dict, rows: list[dict]) -> None:
    ch, oc, why = result["channels"], result["outcomes"], result["cancel_reasons"]
    _sheet(wb, title, [
        *_cols(
            ("订单号", "Order"), ("下单时间", "Placed"), ("客户", "Customer"), ("州", "State"), ("渠道", "Channel"),
            ("报价单", "Quotation"), ("录入人", "Entered by"), ("销售", "Sales rep"), ("状态", "Status"),
            ("结果", "Outcome"), ("取消原因", "Cancel reason"), ("取消人", "Canceled by"),
            ("付款条件", "Terms"), ("已付款", "Paid"), ("付款方式", "Pay method"), ("付款时间", "Paid at"),
            ("金额", "Amount"), ("毛利率", "Margin"), ("客户运费", "Customer freight"), ("仓库", "Warehouse"),
            ("运输方式", "Transport"), ("应发货日", "Ship date"), ("可发货", "Ready"), ("下发仓库", "Released"),
            ("拣货完成", "Picked"), ("出库", "Shipped out"), ("完成时间", "Completed"), ("发货用时(天)", "Ship time (days)"),
            ("已等(天)", "Waiting (days)"), ("人工改过", "Changed by staff"), ("缺货/延误", "Short / delayed"),
            ("代理单", "Agent order"),
        ),
    ], [
        [o["number"], o["created_at"], o["customer"], o["state"], ch[o["channel"]], o["quote_number"], o["creator"], o["rep"],
         o["status"], oc[o["outcome"]], why.get(o["cancel_reason"], ""), o["canceled_by"],
         o["term"], (tr("是", "Yes") if o["paid"] else tr(f"部分（{o['collected']}）", f"Part ({o['collected']})") if o["partial"] else tr("否", "No")), o["pay_method"], o["paid_at"], o["amount"], o["margin"], o["freight"],
         o["warehouse"], o["transport"], o["ship_date"], o["ready_at"], o["released_at"], o["picked_at"], o["shipped_at"],
         o["completed_at"], o["lead_days"],
         o["waiting_days"], "、".join(o["touched_by"]), o["stock_issue"], o["external"]]
        for o in rows
    ], [9, 16, 26, 6, 14, 10, 12, 10, 12, 8, 12, 12, 9, 7, 12, 16, 10, 8, 9, 11, 14, 11, 16, 16, 16, 16, 16, 10, 8, 14, 24, 18])


def workbook(result: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    ch = result["channels"]
    _orders(wb, tr("订单", "Orders"), result, result["orders"])

    _sheet(wb, tr("按周", "By week"), [
        tr("周一", "Monday"), tr("订单", "Orders"), *[ch[c] for c in ch],
        *_cols(("完成", "Completed"), ("取消", "Canceled"), ("进行中", "Open"), ("完成率", "Completion rate"),
               ("完成金额", "Completed amount"), ("下单客户", "Customers"), ("新客户", "New customers")),
    ], [
        [w["day"], w["total"], *[w["channels"][c] for c in ch], w["completed"], w["canceled"], w["open"],
         w["completion_rate"], w["amount_done"], w["customers"], w["new_customers"]]
        for w in result["weeks"]
    ], [11, 7, 12, 14, 12, 7, 7, 8, 8, 11, 9, 8])

    _sheet(wb, tr("客户", "Customers"), [
        *_cols(("客户", "Customer"), ("编号", "Code"), ("州", "State"), ("城市", "City"), ("首单日", "First order"),
               ("首单渠道", "First channel"), ("最近下单", "Last order"), ("距今(天)", "Days since"),
               ("累计订单", "Orders"), ("完成", "Completed"), ("取消", "Canceled"), ("进行中", "Open"),
               ("完成金额", "Completed amount")),
        *[ch[c] for c in ch],
        *_cols(("本期订单", "Orders in range"), ("本期新客", "New in range"), ("复购", "Repeat")),
    ], [
        [r["customer"], r["code"], r["state"], r["city"], r["first_order"], ch[r["first_channel"]], r["last_order"],
         r["days_since_last"], r["orders"], r["completed"], r["canceled"], r["open"], r["amount_done"],
         *[r["channels"][c] for c in ch], r["orders_in_range"], tr("是", "Yes") if r["new_in_range"] else "",
         tr("是", "Yes") if r["repeat"] else ""]
        for r in result["customer_rows"]
    ], [28, 9, 6, 14, 11, 14, 11, 8, 8, 7, 7, 7, 11, 10, 12, 10, 8, 8, 6])

    _orders(wb, tr("待发货积压", "Backlog"), result, result["backlog"])
    _orders(wb, tr("待付款", "Unpaid"), result, result["unpaid"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
