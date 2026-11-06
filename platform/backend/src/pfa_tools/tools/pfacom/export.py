"""Excel export: the range's orders, customers, by-week numbers, and the
orders waiting on someone."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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


def _orders(wb: Workbook, title: str, result: dict, rows: list[dict]) -> None:
    ch, oc, why = result["channels"], result["outcomes"], result["cancel_reasons"]
    _sheet(wb, title, [
        "订单号", "下单时间", "客户", "州", "渠道", "报价单", "录入人", "状态", "结果", "取消原因", "取消人",
        "付款条件", "已付款", "付款方式", "付款时间", "金额", "毛利率", "客户运费", "仓库", "运输方式",
        "应发货日", "可发货", "下发仓库", "拣货完成", "出库", "完成时间", "发货用时(天)", "已等(天)", "人工改过", "缺货/延误", "代理单",
    ], [
        [o["number"], o["created_at"], o["customer"], o["state"], ch[o["channel"]], o["quote_number"], o["creator"],
         o["status"], oc[o["outcome"]], why.get(o["cancel_reason"], ""), o["canceled_by"],
         o["term"], "是" if o["paid"] else "否", o["pay_method"], o["paid_at"], o["amount"], o["margin"], o["freight"],
         o["warehouse"], o["transport"], o["ship_date"], o["ready_at"], o["released_at"], o["picked_at"], o["shipped_at"],
         o["completed_at"], o["lead_days"],
         o["waiting_days"], "、".join(o["touched_by"]), o["stock_issue"], o["external"]]
        for o in rows
    ], [9, 16, 26, 6, 14, 10, 12, 12, 8, 12, 12, 9, 7, 12, 16, 10, 8, 9, 11, 14, 11, 16, 16, 16, 16, 16, 10, 8, 14, 24, 18])


def workbook(result: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    ch = result["channels"]
    _orders(wb, "订单", result, result["orders"])

    _sheet(wb, "按周", [
        "周一", "订单", *[ch[c] for c in ch], "完成", "取消", "进行中", "完成率", "完成金额", "下单客户", "新客户",
    ], [
        [w["day"], w["total"], *[w["channels"][c] for c in ch], w["completed"], w["canceled"], w["open"],
         w["completion_rate"], w["amount_done"], w["customers"], w["new_customers"]]
        for w in result["weeks"]
    ], [11, 7, 12, 14, 12, 7, 7, 8, 8, 11, 9, 8])

    _sheet(wb, "客户", [
        "客户", "编号", "州", "城市", "首单日", "首单渠道", "最近下单", "距今(天)", "累计订单", "完成", "取消",
        "进行中", "完成金额", *[ch[c] for c in ch], "本期订单", "本期新客", "复购",
    ], [
        [r["customer"], r["code"], r["state"], r["city"], r["first_order"], ch[r["first_channel"]], r["last_order"],
         r["days_since_last"], r["orders"], r["completed"], r["canceled"], r["open"], r["amount_done"],
         *[r["channels"][c] for c in ch], r["orders_in_range"], "是" if r["new_in_range"] else "",
         "是" if r["repeat"] else ""]
        for r in result["customer_rows"]
    ], [28, 9, 6, 14, 11, 14, 11, 8, 8, 7, 7, 7, 11, 10, 12, 10, 8, 8, 6])

    _orders(wb, "待发货积压", result, result["backlog"])
    _orders(wb, "待付款", result, result["unpaid"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
