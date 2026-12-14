"""Excel export: the stock page and the listings page, one sheet each."""

import io

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from pfa_tools.core.i18n import tr


def _sheet(wb: Workbook, title: str, header: list[str], rows: list[list]) -> None:
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "B2"
    for i, h in enumerate(header, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(48, len(str(h)) + 4))


def workbook(out: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    whs = out["warehouses"]
    header = ["SKU", tr("品名", "Name"), tr("批次", "Batch"), tr("状态", "Status"), tr("建议", "Suggestions"),
              tr("近7天销量", "Sales 7d"), tr("近30天销量", "Sales 30d"), tr("日均", "Daily"), tr("可卖天数", "Cover days")]
    for w in whs:
        header += [f"{w} {tr('电商现货', 'retail on hand')}", f"{w} {tr('电商在途', 'retail incoming')}",
                   f"{w} {tr('批发可售', 'wholesale on hand')}", f"{w} {tr('批发在途', 'wholesale incoming')}",
                   f"{w} {tr('批发已锁', 'wholesale locked')}"]
    rows = []
    for r in out["skus"]:
        sale = r["sales"] or {}
        line = [r["sku"], r["name"], r["batch"], r["status"], "; ".join(a["text"] for a in r["actions"]),
                sale.get("sale_7"), sale.get("sale_30"), round(r["daily"], 2),
                None if r["cover_days"] is None else round(r["cover_days"], 1)]
        for w in whs:
            c = r["warehouses"].get(w) or {}
            line += [c.get("retail_on_hand"), c.get("retail_incoming"), c.get("wholesale_on_hand"),
                     c.get("wholesale_incoming"), c.get("wholesale_locked")]
        rows.append(line)
    _sheet(wb, tr("库存", "Stock"), header, rows)

    header = ["#", "Temu SKU ID", "Listing", "ITEM NO.", tr("件数", "Pack"), "Type", tr("在售", "Alive"),
              "L (in)", "W (in)", "H (in)", "lb", "oz", tr("总重 lb", "Total lb"),
              tr("NJ 电商可做", "NJ retail can make"), tr("CA 电商可做", "CA retail can make"),
              tr("NJ 含批发可做", "NJ incl. wholesale"), tr("CA 含批发可做", "CA incl. wholesale"), tr("备注", "Note")]
    rows = []
    for l in out["listings"]:
        cap = l["capacity"]
        rows.append([l["listing_no"], l["temu_sku_id"], l["name"], l["item_no"], l["pack"], l["type"],
                     tr("是", "Yes") if l["alive"] else tr("否", "No"),
                     l["length_in"], l["width_in"], l["height_in"], l["weight_lb"], l["weight_oz"],
                     None if l["weight_total_lb"] is None else round(l["weight_total_lb"], 3),
                     cap["NJ"]["retail"], cap["CA"]["retail"], cap["NJ"]["with_wholesale"], cap["CA"]["with_wholesale"],
                     l["note"]])
    _sheet(wb, "Listings", header, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
