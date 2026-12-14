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
    regions = out["regions"]
    header = ["SKU", tr("品名", "Name"), tr("批次", "Batch"), tr("状态", "Status"), tr("建议", "Suggestions"),
              tr("图片", "Picture")]
    for r in regions:
        header += [f"{r} {tr('近7天销量', 'sold 7d')}", f"{r} {tr('近30天销量', 'sold 30d')}",
                   f"{r} {tr('电商可用', 'retail available')}", f"{r} {tr('待收货', 'wait receive')}",
                   f"{r} {tr('批发可用', 'wholesale available')}", f"{r} {tr('可卖天数', 'cover days')}"]
    rows = []
    for s in out["skus"]:
        line = [s["sku"], s["name"], s["batch"], s["status"], "; ".join(a["text"] for a in s["actions"]),
                f"{s['image']}!800x800" if s["image"] else None]
        for r in regions:
            c = (s["regions"] or {}).get(r) or {}
            cover = s["cover_days"].get(r)
            line += [s["sales"]["7"][r], s["sales"]["30"][r], c.get("retail_available"), c.get("wait_receive"),
                     c.get("wholesale_available"), None if cover is None else round(cover, 1)]
        rows.append(line)
    _sheet(wb, tr("库存", "Stock"), header, rows)

    header = ["#", "Temu SKU ID", "Listing", "ITEM NO.", tr("件数", "Pack"), "Type", tr("在售", "Live"),
              tr("在表格里", "In sheet"), tr("近7天卖出", "Sold 7d"), tr("近30天卖出", "Sold 30d"),
              "L (in)", "W (in)", "H (in)", "lb", "oz", tr("总重 lb", "Total lb"),
              tr("NJ 电商可做", "NJ retail can make"), tr("CA 电商可做", "CA retail can make"),
              tr("NJ 含批发可做", "NJ incl. wholesale"), tr("CA 含批发可做", "CA incl. wholesale"), tr("备注", "Note"),
              tr("图片", "Pictures")]
    rows = []
    for l in out["listings"]:
        cap = l["capacity"]
        rows.append([l["listing_no"], l["temu_sku_id"], l["name"], l["item_no"], l["pack"], l["type"],
                     tr("是", "Yes") if l["alive"] else tr("否", "No"),
                     tr("是", "Yes") if l["in_sheet"] else tr("否", "No"), l["sold"]["7"], l["sold"]["30"],
                     l["length_in"], l["width_in"], l["height_in"], l["weight_lb"], l["weight_oz"],
                     None if l["weight_total_lb"] is None else round(l["weight_total_lb"], 3),
                     cap["NJ"]["retail"], cap["CA"]["retail"], cap["NJ"]["with_wholesale"], cap["CA"]["with_wholesale"],
                     l["note"], " ".join(f"{u}!800x800" for u in l["images"]) or None])
    _sheet(wb, "Listings", header, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
