"""TEMU → my168 shipping: the pieces on their own (report, label size,
warehouses, my168 products, labels, export)."""

import io
import re
import zipfile

import openpyxl
import pytest
from pypdf import PdfWriter
from pypdf.generic import NameObject, DecodedStreamObject, DictionaryObject

from pfa_tools.tools.temu_management import packing
from pfa_tools.tools.temu_management.settings import Settings
from pfa_tools.integrations.my168.client import ORDER_TEMPLATE_COLUMNS
from pfa_tools.tools.temu_management.shipping import export, label_size, labels, my168_template, products, report, warehouse
from pfa_tools.tools.temu_management.shipping.models import Batch

NOTICE = "!!! Important pre-shipment reminders: ..."
HEADERS = [
    "Order ID", "order status", "Fulfillment mode", "Logistics service suggestion", "Order item ID",
    "order item status", "Logistics status", "product name by customer order", "product name", "variation",
    "product type", "contribution sku", "SKU ID", "quantity purchased", "quantity to ship", "quantity shipped",
    "quantity canceled", "recipient name", "recipient first name", "recipient last name", "recipient phone number",
    "ship address 1", "ship address 2", "ship address 3", "district", "ship city", "ship state",
    "ship postal code (Must be shipped to the following zip code.)", "ship country", "purchase date",
    "latest shipping time", "latest delivery time", "tracking number",
]


def _xlsx(rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([NOTICE])
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _row(order, item, sku, qty, state="GA", status="Unshipped", tracking="", to_ship=None):
    r = {h: "" for h in HEADERS}
    r.update({
        "Order ID": order, "Order item ID": item, "order item status": status, "SKU ID": sku,
        "quantity purchased": qty, "quantity to ship": qty if to_ship is None else to_ship,
        "ship state": state, "recipient name": "A B", "purchase date": "2026-12-14 10:00",
        "ship postal code (Must be shipped to the following zip code.)": "30301", "tracking number": tracking,
    })
    return [r[h] for h in HEADERS]


# --- report -------------------------------------------------------------------


def test_report_groups_items_and_skips_shipped_and_canceled():
    data = _xlsx([
        _row("PO-1", "i1", 168676250634333, 1),
        _row("PO-1", "i2", "159880157595467", 2),
        _row("PO-2", "i3", "1", 1, status="Canceled"),
        _row("PO-3", "i4", "2", 1, to_ship=0),
    ])
    orders = report.parse(data, "x.xlsx")
    assert [o.order_id for o in orders] == ["PO-1"]
    assert [(l.sku_id, l.quantity) for l in orders[0].lines] == [("168676250634333", 1), ("159880157595467", 2)]
    assert orders[0].state == "GA" and orders[0].zip == "30301"


def test_tracking_numbers_from_second_export():
    data = _xlsx([_row("PO-1", "i1", "5", 1, tracking="SPX123", to_ship=0)])
    assert report.tracking_numbers(data, "x.xlsx") == {"PO-1": "SPX123"}


def test_report_reads_xlsx_that_declares_a_wrong_size():
    """TEMU's xlsx says the sheet is one cell big; the rows must still be read."""
    import re
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(_xlsx([_row("PO-1", "i1", "5", 1)])))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1"', data)
            dst.writestr(name, data)
    assert [o.order_id for o in report.parse(out.getvalue(), "x.xlsx")] == ["PO-1"]


def test_report_without_order_id_header_is_refused():
    wb = openpyxl.Workbook()
    wb.active.append(["foo", "bar"])
    out = io.BytesIO()
    wb.save(out)
    with pytest.raises(ValueError):
        report.parse(out.getvalue(), "x.xlsx")


# --- warehouse ----------------------------------------------------------------

POINTS = {"NJ(Heller)": (40.52, -74.39), "CA": (34.0, -118.22)}


def test_only_one_warehouse_has_stock():
    stock = {"OS140-K-A": {"NJ(Heller)": 0, "CA": 10}}
    c = warehouse.choose({"OS140-K-A": 3}, "NY", stock, POINTS)
    assert c.warehouse == "CA"
    assert stock["OS140-K-A"]["CA"] == 7


def test_both_have_stock_nearest_wins():
    stock = {"X-A": {"NJ(Heller)": 10, "CA": 10}}
    assert warehouse.choose({"X-A": 1}, "Georgia", stock, POINTS).warehouse == "NJ(Heller)"
    assert warehouse.choose({"X-A": 1}, "OR", stock, POINTS).warehouse == "CA"


def test_no_stock_anywhere():
    c = warehouse.choose({"X-A": 5}, "GA", {"X-A": {"CA": 1}}, POINTS)
    assert c.warehouse == "" and "X-A" in c.note


def test_mixed_order_needs_every_sku_in_one_warehouse():
    stock = {"A-A": {"NJ(Heller)": 5, "CA": 5}, "B-A": {"CA": 5}}
    assert warehouse.choose({"A-A": 1, "B-A": 1}, "NJ", stock, POINTS).warehouse == "CA"


# --- labels and export -----------------------------------------------------------


def _pdf(page_texts: list[str]) -> bytes:
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(300, 300)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_label_pages_matched_by_tracking():
    pdf = _pdf(["TRACKING SPXFFC 0089 2261", "nothing here", "1Z999AA10123456784"])
    found, unmatched = labels.match(pdf, {"PO-1": "SPXFFC00892261", "PO-2": "1Z999AA10123456784", "PO-3": "NOPE"})
    assert found == {"PO-1": [0], "PO-2": [2]}
    assert unmatched == [1]
    assert labels.page_count(labels.pages_pdf(pdf, [2, 0])) == 2


def test_picture_only_label_pages_are_read_by_ocr(monkeypatch):
    from pfa_tools.tools.temu_management.shipping import ocr
    asked = []

    def fake(pdf, pages):
        asked.append(pages)
        return {1: "UPS GROUND\nTRACKING #: 1Z 22X 54J YW 3328 1305"}

    monkeypatch.setattr(ocr, "page_texts", fake)
    pdf = _pdf(["TRACKING SPXFFC 0089 2261 SHIP TO SOMEONE", "", "1Z 22X 54J YW 6114 7676 THIS PAGE HAS TEXT"])
    found, unmatched = labels.match(pdf, {"PO-1": "SPXFFC00892261", "PO-2": "1Z22X54JYW33281305",
                                          "PO-3": "1Z22X54JYW61147676"})
    assert asked == [[1]]  # only the page without text
    assert found == {"PO-1": [0], "PO-2": [1], "PO-3": [2]}
    assert unmatched == []


def test_order_import_rows():
    orders = report.parse(_xlsx([_row("PO-1", "i1", "168676250634333", 1)]), "x.xlsx")
    orders[0].warehouse, orders[0].tracking = "NJ(Heller)", "SPX1"
    batch = Batch(id="b", created_at="", orders=orders)
    [row] = export.order_rows(batch, "Temu_TopBrand4Less_BayArea", orders)
    assert row[:6] == ["Temu_TopBrand4Less_BayArea", "NJ(Heller)", "PO-1", "168676250634333", 1, "SPX1"]
    assert row[18] == "GA"
    wb = openpyxl.load_workbook(io.BytesIO(export.order_import(batch, "S", orders)))
    assert wb.active.cell(2, 4).value == "168676250634333"


def test_purchase_list_leaves_out_orders_that_have_a_label():
    orders = report.parse(_xlsx([
        _row("PO-NEW", "i1", "1", 1),
        _row("PO-IN-MY168", "i2", "1", 1),
        _row("PO-TRACKED", "i3", "1", 1, tracking="SPX9"),
    ]), "x.xlsx")
    orders[1].imported = True
    batch = Batch(id="b", created_at="", orders=orders)
    assert [o.order_id for o in export.to_buy(batch)] == ["PO-NEW"]
    wb = openpyxl.load_workbook(io.BytesIO(export.purchase_list(batch)))
    ids = [r[0] for ws in wb.worksheets for r in ws.iter_rows(min_row=2, values_only=True)]
    assert ids == ["PO-NEW"]
    # The weight goes in as whole pounds plus the ounces left over.
    orders[0].package.weight_oz = 46
    ws = openpyxl.load_workbook(io.BytesIO(export.purchase_list(batch))).worksheets[0]
    head = [c.value for c in ws[1]]
    row = [c.value for c in ws[2]]
    assert (row[head.index("Weight (lb)")], row[head.index("Weight (oz)")]) == (2, 14)
    orders[0].skip = True
    assert openpyxl.load_workbook(io.BytesIO(export.purchase_list(batch))).sheetnames


# --- my168's own import template ----------------------------------------------------


def my168_template_xlsx() -> bytes:
    """A small stand-in for my168's "Custom Template Download": the header row
    as shared strings, a hidden warehouse list and a dropdown from it."""
    from xml.sax.saxutils import escape
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    strings = [*ORDER_TEMPLATE_COLUMNS, "NJ(Heller)", "CA"]
    letters = [chr(65 + i) for i in range(len(ORDER_TEMPLATE_COLUMNS))]
    head = "".join(f'<c r="{c}1" t="s"><v>{i}</v></c>' for i, c in enumerate(letters))
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook {ns} {rns}><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/>'
        '<sheet name="WarehouseName" sheetId="2" state="hidden" r:id="rId2"/></sheets>'
        '<definedNames><definedName name="WarehouseNameRange">WarehouseName!$A$1:$A$2</definedName></definedNames></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><dimension ref="A1:Z1"/><sheetData><row r="1">{head}</row></sheetData>'
        '<dataValidations count="1"><dataValidation type="list" sqref="B2:B65536"><formula1>WarehouseNameRange</formula1></dataValidation></dataValidations></worksheet>',
        "xl/worksheets/sheet2.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetData><row r="1"><c r="A1" t="s"><v>26</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>27</v></c></row></sheetData></worksheet>',
        "xl/sharedStrings.xml": '\ufeff<?xml version="1.0" encoding="UTF-8"?><sst ' + ns + f' count="{len(strings)}" uniqueCount="{len(strings)}">'
        + "".join(f'<si><t xml:space="preserve">{escape(x)}</t></si>' for x in strings) + "</sst>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(name, text.encode("utf-8"))
    return out.getvalue()


def test_import_rows_go_into_my168s_own_template():
    orders = report.parse(_xlsx([_row("PO-1", "i1", "168676250634333", 2, state="IL", tracking="SPX1"),
                                 _row("PO-1", "i2", "164553082022233", 1, state="IL", tracking="SPX1")]), "x.xlsx")
    orders[0].warehouse = "NJ(Heller)"
    batch = Batch(id="b", created_at="", orders=orders)
    data = export.order_import(batch, "Shop & Co", orders, my168_template_xlsx())
    wb = openpyxl.load_workbook(io.BytesIO(data))
    # The template's hidden sheet, its name list and the dropdown are kept.
    assert wb.sheetnames == ["Sheet1", "WarehouseName"] and wb["WarehouseName"].sheet_state == "hidden"
    assert "WarehouseNameRange" in wb.defined_names
    ws = wb["Sheet1"]
    assert [str(d.sqref) for d in ws.data_validations.dataValidation] == ["B2:B65536"]
    rows = [list(r) for r in ws.iter_rows(min_row=2, values_only=True)]
    col = {h: i for i, h in enumerate(ORDER_TEMPLATE_COLUMNS)}
    assert [(r[col["Order Number"]], r[col["Product SKU"]], r[col["Quantity"]]) for r in rows] == [
        ("PO-1", "168676250634333", 2), ("PO-1", "164553082022233", 1)]
    assert rows[0][col["Shop Name"]] == "Shop & Co" and rows[0][col["Shipping Warehouse"]] == "NJ(Heller)"
    assert rows[0][col["Tracking Number"]] == "SPX1" and rows[0][col["State"]] == "IL"
    # Text is in the shared string table (like the template), the warehouse
    # reusing the template's own entry; the 15-digit SKU stays text.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        sst = z.read("xl/sharedStrings.xml").decode()
    assert "inlineStr" not in sheet and '<c r="B2" t="s"><v>26</v></c>' in sheet
    assert '<dimension ref="A1:Z3"/>' in sheet
    assert re.search(r'uniqueCount="(\d+)"', sst).group(1) == str(sst.count("<si>"))
    assert "Shop &amp; Co" in sst


def test_template_without_a_needed_column_is_refused():
    with pytest.raises(my168_template.TemplateError):
        my168_template.fill(my168_template_xlsx(), [{"No such column": "x"}])


# --- label size (from the listings' real per-set size) ----------------------------


S = Settings()


def _item(sets=1, size=(4.0, 3.0, 2.0), weight_lb=0.5, **kw):
    return label_size.Item(sku_id="111", sets=sets, name="Dove *3", size=size, weight_lb=weight_lb, **kw)


def test_label_is_the_packing_page_block_plus_buffers():
    lab = label_size.label([_item(sets=2)], S)
    # The packing page's block for 2 sets with no padding, whole inches off:
    exact = packing.best(2, (4.0, 3.0, 2.0), 0.5, packing.Limits(step_in=0.001))
    buffer_in = 3 / 2.54
    want = sorted((label_size.round_up(d + buffer_in, 0.1) for d in (exact.length, exact.width, exact.height)), reverse=True)
    assert [lab.length_in, lab.width_in, lab.height_in] == want
    # 1 lb goods (< 1 kg) + 50 g (1.76 oz), rounded up to a whole ounce
    assert lab.weight_oz == 18
    assert not lab.problem and "×2" in lab.detail


def test_label_rounds_to_tenths_not_whole_inches():
    lab = label_size.label([_item(size=(5.0, 5.0, 17.5))], S)
    assert (lab.length_in, lab.width_in, lab.height_in) == (18.7, 6.2, 6.2)


def test_heavy_goods_get_the_heavy_buffer():
    lab = label_size.label([_item(sets=3, weight_lb=1.0)], S)
    # 3 lb (1.36 kg) + 100 g (3.53 oz) = 51.53 oz → 52 oz = 3 lb 4 oz
    assert lab.weight_oz == 52 and label_size.lb_oz(lab.weight_oz) == (3, 4)


def test_weight_in_pounds_and_ounces():
    assert label_size.lb_oz(46) == (2, 14)
    assert label_size.lb_oz(16) == (1, 0)
    assert label_size.lb_oz(15) == (0, 15)
    assert label_size.lb_oz(45.4) == (2, 13.4)
    assert label_size.lb_oz_text(46) == "2 lb 14 oz"
    # A finer ounce step can still be set.
    tenths = label_size.label([_item(sets=2)], Settings(label_oz_step=0.1))
    assert tenths.weight_oz == label_size.round_up(16 + 50 / 28.349523125, 0.1)


def test_several_listings_are_joined_then_buffered():
    a = label_size.Item(sku_id="1", sets=1, name="A", size=(10.0, 5.0, 2.0), weight_lb=1)
    b = label_size.Item(sku_id="2", sets=1, name="B", size=(10.0, 5.0, 2.0), weight_lb=1)
    lab = label_size.label([a, b], S)
    b_in = 3 / 2.54
    assert (lab.length_in, lab.width_in, lab.height_in) == tuple(
        label_size.round_up(x + b_in, 0.1) for x in (10.0, 5.0, 4.0))
    assert "A ×1" in lab.detail and "B ×1" in lab.detail


def test_missing_size_or_weight_is_flagged():
    assert "缺尺寸" in label_size.label([_item(size=None)], S).problem
    assert "缺重量" in label_size.label([_item(weight_lb=None)], S).problem
    lab = label_size.label([_item(weight_lb=None, fallback_weight_lb=0.5)], S)
    assert not lab.problem and "my168" in lab.detail


def test_whole_inch_step_keeps_the_packing_page_unchanged():
    lim = packing.Limits()
    assert lim.step_in == 1.0
    p = packing.best(1, (4.2, 3.1, 2.05), 0.5, lim)
    assert (p.length, p.width, p.height) == (5, 4, 3)
    tenths = packing.best(1, (4.2, 3.1, 2.05), 0.5, packing.Limits(step_in=0.1))
    assert (tenths.length, tenths.width, tenths.height) == (4.2, 3.1, 2.1)


# --- listings ↔ my168 products ------------------------------------------------------


def _listing(sku_id, item_no, comps, warning="", in_sheet=1):
    return {"id": 1, "listing_no": 2, "temu_sku_id": sku_id, "name": item_no, "item_no": item_no, "pack": 2,
            "type": "", "components": [{"sku": s, "units": u} for s, u in comps], "warning": warning, "in_sheet": in_sheet}


def test_compare_and_names():
    listings = [
        _listing("111", "OS140-K", [("OS140-K", 2)]),
        _listing("222", "OS140-W", [("OS140-W", 3)]),
        _listing("333", "OS140-R", [("OS140-R", 3)]),
        _listing("", "NO-ID", [("X", 1)]),
        _listing("444", "A+B", [("A", 1)], warning="units add up to 1, pack is 3"),
        _listing("555", "GONE", [("G", 1)], in_sheet=0),
    ]
    found = [
        {"number": "111", "subs": [{"productNumber": "OS140-K-A", "quantity": 2}]},
        {"number": "222", "subs": [{"productNumber": "OS140-W-A", "quantity": 2}]},
    ]
    status = {r["sku_id"]: r["status"] for r in products.compare(listings, found)}
    assert status == {"111": "exists", "222": "different", "333": "missing", "444": "problem"}
    assert products.product_name([("OS140-K", 2)]) == "OS140-K-2"
    assert products.product_name([("A", 2), ("B", 2)]) == "(A+B)-2"


def test_build_command_matches_portal_shape():
    cmd = products.build_command("111", [("OS140-K", 2)], "shop-1",
                                 {"OS140-K-A": {"id": "p1", "number": "OS140-K-A", "name": "Old Spice"}})
    assert cmd["number"] == "111" and cmd["name"] == "OS140-K-2" and cmd["onlineShopId"] == "shop-1"
    assert cmd["subs"][0]["productId"] == "p1" and cmd["subs"][0]["quantity"] == 2
