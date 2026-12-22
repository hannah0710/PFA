import csv
import io
import math
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from pfa_tools.tools.temu_management import catalog, compute, sheet, source, store
from pfa_tools.tools.temu_management.settings import Settings

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone(timedelta(hours=-5)))


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "path", lambda: tmp_path / "temu.db")


SUMMARY = [
    ["Batch", "ITEM NO.", "Product Desprition", "PIC", "Brand"],
    ["1", "DBW550GE", "Dove Body Wash GE", "", "Dove"],
    ["", "DBW550PL", "Dove Body Wash PL", "", "Dove"],
    ["", "OS140-W", "Old Spice W", "", "Old Spice"],
]
LISTING = [
    ["batch", "#", "Temu SKU ID", "Listing", "ITEM NO.", "PIC", "Brand", "Pack", "x", "x", "x", "x", "Type"],
    ["1", "1", "173349175097285", "Dove GE *3", "DBW550GE", "", "Dove", "3", "", "", "", "", "same *3"],
    ["", "2", "", "Dove Mix", "DBW550GE+DBW550PL", "", "Dove", "2", "", "", "", "", "mix *2"],
    ["", "3", "", "OS mix", "OS140-W + DBW550PL*2", "", "x", "8", "", "", "", "", "mix *8"],
]


def _wb(summary=SUMMARY, listing=LISTING):
    return catalog.parse(summary, listing)


# --- catalog ------------------------------------------------------------------------


@pytest.mark.parametrize("item,pack,want", [
    ("FB60818", 6, [("FB60818", 6)]),
    ("A+B+C", 3, [("A", 1), ("B", 1), ("C", 1)]),
    ("A*2 + B*2 + C*2", 6, [("A", 2), ("B", 2), ("C", 2)]),
    ("W + R + L + K*2", 8, [("W", 2), ("R", 2), ("L", 2), ("K", 2)]),
    ("A+B+C+D+E+F", 12, [(x, 2) for x in "ABCDEF"]),
])
def test_components(item, pack, want):
    comps, warning = catalog.components(item, pack)
    assert [(c.sku, c.units) for c in comps] == want
    assert warning == ""


def test_components_that_do_not_add_up_are_flagged():
    comps, warning = catalog.components("A + B*2", 7)
    assert [(c.sku, c.units) for c in comps] == [("A", 1), ("B", 2)]
    assert "7" in warning


def test_parse_csv_rows():
    wb = _wb()
    assert [p.sku for p in wb.products] == ["DBW550GE", "DBW550PL", "OS140-W"]
    assert wb.listings[0].temu_sku_id == "173349175097285"
    assert wb.listings[1].batch == 1  # carried down from the row above
    assert [(c.sku, c.units) for c in wb.listings[2].components] == [("OS140-W", 4), ("DBW550PL", 4)]


def test_parse_rejects_sheets_without_headers():
    with pytest.raises(catalog.CatalogError):
        catalog.parse([["nothing"]], [["here"]])


# --- sheet --------------------------------------------------------------------------------


def _mock_http(monkeypatch, handler):
    import httpx

    real = httpx.Client
    monkeypatch.setattr(sheet.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_sheet_export_url():
    url = "https://docs.google.com/spreadsheets/d/1I2cXKnX_Z-1/edit?gid=5#gid=5"
    assert sheet.export_url(url, "42") == "https://docs.google.com/spreadsheets/d/1I2cXKnX_Z-1/export?format=csv&gid=42"
    with pytest.raises(sheet.SheetError):
        sheet.sheet_id("https://example.com/x")


def test_sheet_fetch_reads_both_tabs(monkeypatch):
    import httpx

    def csv_of(rows):
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        return buf.getvalue().encode()

    _mock_http(monkeypatch, lambda request: httpx.Response(
        200, content=csv_of(SUMMARY if request.url.params["gid"] == "0" else LISTING),
        headers={"content-type": "text/csv"}))
    wb = sheet.fetch("https://docs.google.com/spreadsheets/d/abc/edit", "0", "9")
    assert len(wb.products) == 3 and len(wb.listings) == 3


def test_private_sheet_is_reported(monkeypatch):
    import httpx

    _mock_http(monkeypatch, lambda request: httpx.Response(
        200, content=b"<html>sign in</html>", headers={"content-type": "text/html"}))
    with pytest.raises(sheet.SheetError):
        sheet.fetch("https://docs.google.com/spreadsheets/d/abc/edit", "0", "9")


# --- store: sync keeps people's entries ----------------------------------------------------


def test_sync_keeps_entries_when_rows_move():
    store.sync_catalog(_wb())
    by_name = {l["name"]: l for l in store.listings()}
    store.update_listing(by_name["Dove Mix"]["id"], {"length_in": 5.5, "weight_lb": 1, "weight_oz": 4})
    store.update_listing(by_name["Dove GE *3"]["id"], {"note": "box A"})
    # Someone inserts a row at the top and renumbers.
    moved = [LISTING[0], ["1", "1", "", "New one", "OS140-W", "", "", "1", "", "", "", "", "same *1"]] + [
        [r[0], str(int(r[1]) + 1), *r[2:]] for r in LISTING[1:]]
    out = store.sync_catalog(_wb(listing=moved))
    assert out["added"] == 1 and out["removed"] == 0
    after = {l["name"]: l for l in store.listings()}
    assert after["Dove Mix"]["id"] == by_name["Dove Mix"]["id"]
    assert after["Dove Mix"]["listing_no"] == 3
    assert (after["Dove Mix"]["length_in"], after["Dove Mix"]["weight_oz"]) == (5.5, 4.0)
    assert after["Dove GE *3"]["note"] == "box A"


def test_sync_marks_removed_listings_and_products():
    store.sync_catalog(_wb())
    out = store.sync_catalog(_wb(summary=SUMMARY[:3], listing=LISTING[:3]))
    assert out["removed"] == 1
    gone = [l for l in store.listings() if not l["in_sheet"]]
    assert [l["name"] for l in gone] == ["OS mix"]
    # OS140-W left Summary but a removed listing doesn't keep it; the remaining
    # listings don't use it either.
    assert "OS140-W" not in {p["sku"] for p in store.products()}


def test_edits_are_logged_once_per_change():
    store.sync_catalog(_wb())
    lid = store.listings()[0]["id"]
    store.update_listing(lid, {"length_in": 5})
    store.update_listing(lid, {"length_in": 5})
    store.update_listing(lid, {"length_in": None, "note": "x"})
    edits = store.edits(lid)
    assert [(e["field"], e["old"], e["new"]) for e in reversed(edits)] == [
        ("length_in", None, "5.0"), ("length_in", "5.0", None), ("note", "", "x"),
    ]


def test_update_rejects_unknown_fields_and_negatives():
    store.sync_catalog(_wb())
    lid = store.listings()[0]["id"]
    with pytest.raises(ValueError):
        store.update_listing(lid, {"name": "x"})
    with pytest.raises(ValueError):  # live comes from the Temu SKU ID now
        store.update_listing(lid, {"alive": False})
    with pytest.raises(ValueError):
        store.update_listing(lid, {"weight_lb": -1})
    with pytest.raises(KeyError):
        store.update_listing(999, {"note": "x"})


def test_migrates_a_version_1_database(tmp_path):
    db = sqlite3.connect(tmp_path / "temu.db")
    db.executescript("""
        CREATE TABLE products (sku TEXT PRIMARY KEY, name TEXT, brand TEXT, batch INTEGER, pack TEXT, imported_at TEXT);
        CREATE TABLE listings (listing_no INTEGER PRIMARY KEY, temu_sku_id TEXT, name TEXT, item_no TEXT, batch INTEGER,
            brand TEXT, pack INTEGER, type TEXT, components TEXT, warning TEXT, length_in REAL, width_in REAL,
            height_in REAL, weight_lb REAL, weight_oz REAL, alive INTEGER, note TEXT, imported_at TEXT, updated_at TEXT);
        CREATE TABLE listing_edits (id INTEGER PRIMARY KEY AUTOINCREMENT, listing_no INTEGER, at TEXT, field TEXT, old TEXT, new TEXT);
        CREATE TABLE pulls (id INTEGER PRIMARY KEY);
        INSERT INTO products VALUES ('DBW550GE', 'Dove', 'Dove', 1, '', 'x');
        INSERT INTO listings VALUES (7, '', 'Dove Mix', 'DBW550GE+DBW550PL', 1, 'Dove', 2, 'mix *2', '[]', '',
            6.0, NULL, NULL, NULL, NULL, 0, 'n', 'x', NULL);
        INSERT INTO listing_edits (listing_no, at, field, old, new) VALUES (7, 't', 'length_in', NULL, '6.0');
    """)
    db.commit()
    db.close()
    [l] = store.listings()
    assert (l["id"], l["listing_no"], l["length_in"], l["alive"], l["note"]) == (7, 7, 6.0, False, "n")  # no Temu ID
    assert [e["field"] for e in store.edits(7)] == ["length_in"]
    store.sync_catalog(_wb(listing=[LISTING[0], ["1", "2", "", "Dove Mix", "DBW550GE+DBW550PL", "", "Dove", "2"]]))
    [l] = [x for x in store.listings() if x["in_sheet"]]
    assert l["id"] == 7 and l["listing_no"] == 2 and l["length_in"] == 6.0


# --- source (my168 shapes) -----------------------------------------------------------------


def test_stock_rows_from_my168():
    row = {"number": "DBW550GE-A", "name": "Dove", "sum": [
        {"warehouseName": "NJ(Heller)", "quantityAvailable": 50, "quantityWaitReceive": 12, "quantityOutbounding": 1,
         "quantityAbnormal": 1, "quantityWholesaleAvaialble": 240, "quantityOrderLock": 24, "rate": 12},
    ]}
    [r] = source.stock_rows(row)
    assert r["retail_sku"] == "DBW550GE-A" and r["warehouse"] == "NJ(Heller)"
    assert (r["retail_available"], r["wait_receive"], r["wholesale_available"], r["wholesale_locked"], r["case_rate"]) == (
        50, 12, 240, 24, 12)


def test_order_detail_and_times():
    order = {"status": 30, "statusName": "Shipped", "subs": [
        {"id": "L1", "shopProductNumber": "168676250634333", "shopProductName": "(A+B)-2", "quantity": 1,
         "productNumber": "A-A", "items": [
             {"id": "I1", "productNumber": "A-A", "productName": "A", "quantity": 2},
             {"id": "I2", "productNumber": "B-A", "productName": "B", "quantity": 2}]},
        {"id": "L2", "shopProductNumber": "999", "shopProductName": "C", "quantity": 3, "productNumber": "C-A", "items": []},
    ]}
    d = source.order_detail(order)
    assert d["final"] is True
    assert [(i["product_number"], i["quantity"]) for i in d["lines"][0]["items"]] == [("A-A", 2), ("B-A", 2)]
    assert [(i["product_number"], i["quantity"]) for i in d["lines"][1]["items"]] == [("C-A", 3)]
    local = datetime.fromisoformat(source.local_time("2026-12-15T00:20:01.583+08:00"))
    assert local == datetime(2026, 12, 14, 16, 20, 1, tzinfo=timezone.utc)
    assert not source.is_final(20, "Being shipped out") and source.is_final(-1, "") and source.is_final(5, "Cancelled")


def test_fetch_with_fake_client(monkeypatch):
    class Fake:
        requests = 0

        def __init__(self, session, concurrency=6):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def warehouses(self):
            return [{"key": "w1", "name": "NJ(Heller)"}]

        def paged(self, url, filter_, **kw):
            assert filter_["warehouseIds"] == ["w1"]
            if url == source.api.STOCK_PAGED:
                return [{"number": "DBW550GE-A", "sum": [{"warehouseName": "NJ(Heller)", "quantityAvailable": 5}]}]
            return [{"id": "o1", "number": "PO-1", "shopName": "Temu_X", "platformName": "Temu",
                     "warehouseName": "NJ(Heller)", "status": 30, "statusName": "Shipped",
                     "createTime": "2026-12-13T10:00:00+08:00"}]

        def post(self, url, **form):
            assert url == source.api.ORDER_GET and form["id"] == "o1"
            return {"status": 30, "statusName": "Shipped", "subs": [
                {"id": "L1", "shopProductNumber": "173349175097285", "quantity": 1, "productNumber": "DBW550GE-A",
                 "items": [{"id": "I1", "productNumber": "DBW550GE-A", "quantity": 3}]}]}

        def map(self, fn, items, progress=None):
            return [fn(i) for i in items]

    monkeypatch.setattr(source, "My168Client", Fake)
    monkeypatch.setattr(source.sessions, "get", lambda: None)
    out = source.fetch(30)
    assert (out["stock_rows"], out["orders"], out["details_read"]) == (1, 1, 1)
    # A shipped order already read isn't read again.
    out = source.fetch(30)
    assert out["details_read"] == 0
    [o] = store.orders()
    assert o["lines"][0]["items"][0]["quantity"] == 3


# --- compute --------------------------------------------------------------------------------


def _cell(**kw):
    out = {k: 0.0 for k in store.STOCK_FIELDS}
    out.update(kw)
    return out


def test_sku_matcher():
    m = compute.SkuMatcher(["OS140-W", "OS140", "DBW550GE"])
    assert m("DBW550GE-A") == "DBW550GE"
    assert m("OS140-W-A") == "OS140-W"  # the longest SKU wins
    assert m("XYZ-A") is None


def test_merge_sums_retail_and_takes_wholesale_once():
    m = compute.SkuMatcher(["X"])
    rows = [
        {"retail_sku": "X-A", "warehouse": "CA", "retail_available": 5, "wholesale_available": 100, "case_rate": 12},
        {"retail_sku": "X-B", "warehouse": "CA", "retail_available": 7, "wholesale_available": 100},
    ]
    stock, retail, case = compute.merge_stock(rows, m)
    assert stock["X"]["CA"]["retail_available"] == 12 and stock["X"]["CA"]["wholesale_available"] == 100
    assert retail["X"] == ["X-A", "X-B"] and case["X"] == 12


def test_suggest_wholesale_first_then_transfer_then_purchase():
    s = Settings(target_days=30, low_days=14, whole_cases=True)
    regions = {"NJ": _cell(retail_available=20, wholesale_available=48), "CA": _cell(retail_available=400)}
    actions = compute.suggest(regions, {"NJ": 5, "CA": 5}, 12, s)
    assert [(a["kind"], a["region"], a["qty"]) for a in actions] == [("to_retail", "NJ", 48), ("transfer", "NJ", 84)]


def test_suggest_purchase_and_nothing_without_demand():
    empty = {"NJ": _cell(), "CA": _cell()}
    assert [(a["kind"], a["qty"]) for a in compute.suggest(empty, {"NJ": 2, "CA": 0}, 12, Settings())] == [("purchase", 60)]
    assert compute.suggest(empty, {"NJ": 0, "CA": 0}, 12, Settings()) == []
    assert {a["region"] for a in compute.suggest(empty, {}, 12, Settings(min_retail_pcs=24))} == {"NJ", "CA"}


def _order(created, warehouse, lines, status=30, name="Shipped"):
    return {"id": created, "number": created, "shop": "Temu_X", "platform": "Temu", "warehouse": warehouse,
            "status": status, "status_name": name, "created_at": created, "lines": lines}


def _line(shop_sku, qty, items):
    return {"shop_sku": shop_sku, "shop_name": "n", "quantity": qty,
            "items": [{"product_number": p, "quantity": q} for p, q in items]}


def test_compute_sales_by_region_and_listing():
    store.sync_catalog(_wb())  # only "Dove GE *3" has a Temu SKU ID, so only it is live
    stock = [
        {"retail_sku": "DBW550GE-A", "warehouse": "NJ(Heller)", "retail_available": 10, "wholesale_available": 120},
        {"retail_sku": "DBW550PL-A", "warehouse": "NJ(Heller)", "retail_available": 4},
        {"retail_sku": "OS140-W-A", "warehouse": "CA", "retail_available": 1},
    ]
    store.save_pull(stock, 1, 0, [])
    day = lambda d: (NOW - timedelta(days=d)).isoformat()
    orders = [
        _order(day(1), "NJ(Heller)", [_line("173349175097285", 2, [("DBW550GE-A", 6)])]),
        _order(day(10), "CA", [_line("173349175097285", 1, [("DBW550GE-A", 3)])]),
        _order(day(2), "CA", [_line("173349175097285", 5, [("DBW550GE-A", 15)])], status=-1, name="Cancelled"),
        _order(day(40), "CA", [_line("173349175097285", 9, [("DBW550GE-A", 27)])]),
        _order(day(3), "NJ(Heller)", [_line("555", 1, [("ZZZ-A", 1)])]),
    ]
    out = compute.compute(store.pull(), store.products(), store.listings(), orders, Settings(), NOW)
    ge = next(r for r in out["skus"] if r["sku"] == "DBW550GE")
    assert ge["sales"]["7"] == {"NJ": 6.0, "CA": 0.0}
    assert ge["sales"]["30"] == {"NJ": 6.0, "CA": 3.0}
    l1 = next(l for l in out["listings"] if l["temu_sku_id"] == "173349175097285")
    assert l1["sold"] == {"7": 2.0, "30": 3.0}
    assert l1["capacity"]["NJ"] == {"retail": 3, "with_wholesale": 43}
    mix = next(l for l in out["listings"] if l["name"] == "Dove Mix")
    assert mix["capacity"]["NJ"]["retail"] == 4
    assert [u["temu_sku_id"] for u in out["unknown_listings"]] == ["555"]
    assert out["unknown_items"] == {"ZZZ-A": 1.0}
    statuses = {r["sku"]: r["status"] for r in out["skus"]}
    assert statuses["OS140-W"] == "inactive" and statuses["DBW550PL"] == "inactive"
    assert [l["alive"] for l in out["listings"]] == [True, False, False]
    assert out["orders_counted"] == 3


# --- api ------------------------------------------------------------------------------------


def test_api_edit_and_result(monkeypatch):
    from pfa_tools.api.main import create_app

    store.sync_catalog(_wb())
    client = TestClient(create_app())
    lid = store.listings()[1]["id"]
    res = client.patch(f"/api/temu_management/listings/{lid}", json={"weight_lb": 2, "weight_oz": 8, "note": "n"})
    assert res.status_code == 200 and res.json()["alive"] is False
    assert client.patch(f"/api/temu_management/listings/{lid}", json={"weight_lb": -2}).status_code == 422
    out = client.get("/api/temu_management/result").json()
    l2 = next(l for l in out["listings"] if l["id"] == lid)
    assert l2["weight_total_lb"] == 2.5
    assert out["pull"] is None and all(r["status"] == "missing" for r in out["skus"])
    assert out["sync"]["listings"] == 3
    assert len(client.get(f"/api/temu_management/listings/{lid}/edits").json()) == 3
    assert client.get("/api/temu_management/export").status_code == 200
    assert client.get("/api/temu_management/orders?days=30").json() == []

    def private():
        raise sheet.SheetError("private")

    monkeypatch.setattr("pfa_tools.tools.temu_management.service.sync_sheet", private)
    res = client.post("/api/temu_management/sync")
    assert res.status_code == 400 and "private" in res.json()["detail"]


def test_a_selling_sku_without_stock_rows_is_out_of_stock_not_missing():
    store.sync_catalog(_wb())
    store.save_pull([], 1, 0, [])
    orders = [_order((NOW - timedelta(days=2)).isoformat(), "NJ(Heller)", [_line("x", 1, [("DBW550GE-A", 20)])])]
    out = compute.compute(store.pull(), store.products(), store.listings(), orders, Settings(), NOW)
    pl = next(r for r in out["skus"] if r["sku"] == "DBW550GE")
    assert pl["found"] and pl["status"] == "purchase"
    assert next(r for r in out["skus"] if r["sku"] == "OS140-W")["status"] == "missing"


# --- packing ------------------------------------------------------------------------------

from pfa_tools.tools.temu_management import packing  # noqa: E402

LIM = packing.Limits()


def test_one_set_is_its_own_box():
    out = packing.plan(1, (10, 6, 4), 2.0, LIM)
    [p] = out["parcels"]
    assert (p["length"], p["width"], p["height"]) == (10, 6, 4)
    assert p["billable_lb"] == 2  # 240 / 139 = 1.73 dim, 2 actual
    assert out["saved_lb"] == 0


def test_flat_boxes_stack_into_a_cube():
    # 8 sets of 12 x 12 x 2: a stack of 8 (12x12x16) beats a 2x2x2 of flats or a row.
    out = packing.plan(8, (12, 12, 2), 1.0, LIM)
    [p] = out["parcels"]
    assert sorted((p["length"], p["width"], p["height"])) == [12, 12, 16]
    assert p["billable_lb"] == math.ceil(12 * 12 * 16 / 139)
    assert p["spare_slots"] == 0


def test_dim_weight_drives_the_choice_and_saves_vs_separate():
    out = packing.plan(4, (9, 5, 3), 0.5, LIM)
    assert out["billable_lb"] <= out["separately_billable_lb"]
    assert out["parcels"][0]["billable_lb"] == min(p["billable_lb"] for p in [out["parcels"][0], *out["alternatives"]])


def test_part_full_layer_is_allowed():
    out = packing.plan(7, (4, 4, 4), 0.1, LIM)
    p = out["parcels"][0]
    assert p["grid"][0] * p["grid"][1] * p["grid"][2] - 7 == p["spare_slots"] < 4


def test_too_heavy_splits_into_parcels():
    out = packing.plan(10, (10, 10, 10), 20.0, packing.Limits(max_weight_lb=50))
    assert [p["sets"] for p in out["parcels"]] == [2, 2, 2, 2, 2]
    assert out["actual_lb"] == 200


def test_padding_and_box_weight():
    out = packing.plan(2, (10, 5, 5), 1.0, packing.Limits(padding_in=1, box_weight_lb=0.5))
    p = out["parcels"][0]
    assert sorted((p["length"], p["width"], p["height"])) == [6, 11, 11]
    assert p["actual_lb"] == 2.5


def test_pack_api(monkeypatch):
    from pfa_tools.api.main import create_app

    store.sync_catalog(_wb())
    client = TestClient(create_app())
    lid = store.listings()[0]["id"]
    assert client.get(f"/api/temu_management/listings/{lid}/pack?sets=3").status_code == 400  # no size yet
    store.update_listing(lid, {"length_in": 8, "width_in": 4, "height_in": 3, "weight_lb": 1, "weight_oz": 8})
    res = client.get(f"/api/temu_management/listings/{lid}/pack?sets=3")
    assert res.status_code == 200 and res.json()["set_weight_lb"] == 1.5
    assert client.get(f"/api/temu_management/listings/{lid}/pack?sets=0").status_code == 422


# --- pictures -------------------------------------------------------------------------------


def test_image_base():
    assert sheet.image_base("https://res.pfa.com/images/stores/703/33/49-600x600.jpg?rn=9") == "https://res.pfa.com/images/stores/703/33/49.jpg"
    assert sheet.image_base("/images/stores/703/221/51.jpg!800x800") == "https://res.pfa.com/images/stores/703/221/51.jpg"
    assert sheet.image_base("") == ""


def test_read_images_from_linked_sku_cells(monkeypatch):
    import httpx
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["SKU", "PIC"])
    ws.append(["DBW550GE"])
    ws["A2"].hyperlink = "https://res.pfa.com/images/stores/1/2/3-600x600.jpg?rn=1"
    ws.append(["OS140-W"])  # no link
    buf = io.BytesIO()
    wb.save(buf)
    _mock_http(monkeypatch, lambda request: httpx.Response(200, content=buf.getvalue(), headers={"content-type": "application/vnd.openxmlformats"}))
    with sheet.httpx.Client() as client:
        assert sheet.read_images("https://docs.google.com/spreadsheets/d/abc/edit", "5", client) == {
            "DBW550GE": "https://res.pfa.com/images/stores/1/2/3.jpg"}


def test_pictures_from_sheet_then_my168():
    wb = _wb()
    wb.images = {"DBW550GE": "https://res.pfa.com/a.jpg"}
    store.sync_catalog(wb)
    store.save_pull([{"retail_sku": "DBW550PL-A", "warehouse": "CA", "image_path": "/images/b.jpg!800x800"},
                     {"retail_sku": "DBW550GE-A", "warehouse": "CA", "image_path": "/images/c.jpg"}], 1, 0, [])
    out = compute.compute(store.pull(), store.products(), store.listings(), [], Settings(), NOW)
    img = {r["sku"]: r["image"] for r in out["skus"]}
    assert img == {"DBW550GE": "https://res.pfa.com/a.jpg", "DBW550PL": "https://res.pfa.com/images/b.jpg", "OS140-W": ""}
    mix = next(l for l in out["listings"] if l["name"] == "Dove Mix")
    assert mix["images"] == ["https://res.pfa.com/a.jpg", "https://res.pfa.com/images/b.jpg"]
    # A later sync without a picture keeps the one already stored.
    store.sync_catalog(_wb())
    assert next(p for p in store.products() if p["sku"] == "DBW550GE")["image_url"] == "https://res.pfa.com/a.jpg"


# --- sizes & weights in the sheet (Apps Script) ----------------------------------------------

from pfa_tools.tools.temu_management import service, specs  # noqa: E402
from pfa_tools.tools.temu_management import settings as settings_mod  # noqa: E402


class FakeScript:
    """The Apps Script web app: the Listing Specs tab in memory."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.log: list[dict] = []
        self.up = True

    def __call__(self, request):
        import json as _json
        import httpx

        if not self.up:
            return httpx.Response(503, text="down")
        if request.method == "GET":
            ok = request.url.params.get("token") == "s3cret"
            return httpx.Response(200, json={"ok": ok, "rows": list(self.rows.values())} if ok else {"ok": False, "error": "bad token"})
        body = _json.loads(request.content)
        if body["token"] != "s3cret":
            return httpx.Response(200, json={"ok": False, "error": "bad token"})
        for r in body["rows"]:
            self.rows[r["Key"]] = r
        self.log += body["log"]
        return httpx.Response(200, json={"ok": True, "written": len(body["rows"])})


@pytest.fixture
def script(monkeypatch, tmp_path):
    import httpx

    fake = FakeScript()
    real = httpx.Client
    monkeypatch.setattr(specs.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **{k: v for k, v in kw.items() if k != "transport"}))
    monkeypatch.setattr(settings_mod, "_path", lambda: tmp_path / "settings.json")
    settings_mod.save(Settings(specs_url="https://script.google.com/macros/s/x/exec", specs_token="s3cret", user_name="Hannah"))
    store.sync_catalog(_wb())
    return fake


def test_page_edit_is_written_to_the_sheet(script):
    from pfa_tools.api.main import create_app

    client = TestClient(create_app())
    lid = store.listings()[0]["id"]
    res = client.patch(f"/api/temu_management/listings/{lid}", json={"length_in": 8, "weight_oz": 5})
    assert res.json()["sheet"] == "synced"
    row = script.rows["temu:173349175097285"]
    assert (row["L (in)"], row["Weight oz"], row["Updated by"], row["Listing"]) == (8.0, 5.0, "Hannah", "Dove GE *3")
    assert {(e["Field"], e["New"]) for e in script.log} == {("L (in)", 8.0), ("Weight oz", 5.0)}
    assert store.listing(lid)["spec_dirty"] is False


def test_offline_edit_waits_for_the_next_sync(script):
    from pfa_tools.api.main import create_app

    client = TestClient(create_app())
    lid = [l for l in store.listings() if l["name"] == "Dove Mix"][0]["id"]
    script.up = False
    assert client.patch(f"/api/temu_management/listings/{lid}", json={"height_in": 3}).json()["sheet"] == "pending"
    assert store.listing(lid)["spec_dirty"] is True
    script.up = True
    out = service.sync_specs()
    assert out["pushed"] == 1 and store.listing(lid)["spec_dirty"] is False
    assert script.rows["item:DBW550GE+DBW550PL|Dove Mix"]["H (in)"] == 3.0


def test_sheet_wins_on_sync_and_keeps_unsynced_edits(script):
    service.push_all()
    ge = [l for l in store.listings() if l["name"] == "Dove GE *3"][0]
    mix = [l for l in store.listings() if l["name"] == "Dove Mix"][0]
    # A coworker types numbers straight into the sheet.
    script.rows["temu:173349175097285"].update({"L (in)": "9.5", "Weight lb": 2, "Note": "measured"})
    script.rows["item:DBW550GE+DBW550PL|Dove Mix"].update({"W (in)": 4})
    # …while this copy has an edit to Dove Mix it couldn't send yet.
    store.update_listing(mix["id"], {"width_in": 7})
    script.up = True
    with specs.Client("https://script.google.com/macros/s/x/exec", "s3cret") as c:
        applied = store.apply_specs(c.fetch())
    assert applied["updated"] == 1
    got = store.listing(ge["id"])
    assert (got["length_in"], got["weight_lb"], got["note"], got["spec_dirty"]) == (9.5, 2.0, "measured", False)
    assert store.listing(mix["id"])["width_in"] == 7.0  # unsynced local edit not overwritten
    assert store.edits(ge["id"])[0]["source"] == "sheet"


def test_renamed_listing_falls_back_to_number(script):
    store.update_listing(store.listings()[2]["id"], {"note": "x"})
    service.sync_specs()
    row = script.rows.pop("item:OS140-W + DBW550PL*2|OS mix")
    script.rows["item:old|old"] = {**row, "Key": "item:old|old", "Note": "from sheet"}
    store.apply_specs(list(script.rows.values()))
    assert store.listings()[2]["note"] == "from sheet"


def _with_sku_id(name, sku_id):
    """The Listing tab after someone fills in or replaces a Temu SKU ID."""
    listing = [list(r) for r in LISTING]
    id_col, name_col = listing[0].index("Temu SKU ID"), listing[0].index("Listing")
    next(r for r in listing if r[name_col] == name)[id_col] = sku_id
    return _wb(listing=listing)


@pytest.mark.parametrize("name", ["Dove Mix", "Dove GE *3"])  # ID filled in, ID replaced
def test_edit_after_a_new_sku_id_is_not_reverted_by_the_old_row(script, name):
    lid = next(l["id"] for l in store.listings() if l["name"] == name)
    store.update_listing(lid, {"length_in": 8, "note": "old"})
    service.push_all()

    store.sync_catalog(_with_sku_id(name, "163436390543982"))
    service.sync_specs()
    assert store.listing(lid)["length_in"] == 8.0  # only the old row exists: still used

    store.update_listing(lid, {"length_in": 11, "note": "new"})
    for _ in range(3):  # the first adds a row under the new key; the old one stays in the sheet
        service.sync_specs()
        got = store.listing(lid)
        assert (got["length_in"], got["note"]) == (11.0, "new")

    # The new row stays the one that counts, wherever it is in the tab.
    script.rows["temu:163436390543982"]["L (in)"] = 12
    store.apply_specs(list(reversed(script.rows.values())))
    assert store.listing(lid)["length_in"] == 12.0


def test_newest_old_row_counts_when_the_sku_id_changed_twice(script):
    service.push_all()
    lid = next(l["id"] for l in store.listings() if l["name"] == "Dove Mix")
    for sku_id, length in (("163436390543982", 9), ("170033460282096", 10)):
        store.sync_catalog(_with_sku_id("Dove Mix", sku_id))
        store.update_listing(lid, {"length_in": length})
        service.sync_specs()
    store.sync_catalog(_with_sku_id("Dove Mix", "163436390546903"))
    edits = len(store.edits(lid))
    service.sync_specs()
    assert store.listing(lid)["length_in"] == 10.0
    assert len(store.edits(lid)) == edits  # no back-and-forth in the change log


def test_bad_secret_is_explained(script):
    settings_mod.save(Settings(specs_url="https://script.google.com/macros/s/x/exec", specs_token="nope"))
    with pytest.raises(specs.SpecsError):
        service.sync_specs()
