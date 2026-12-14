"""The whole shipping flow against a fake my168: upload → prepare → labels →
submit → confirm, plus creating the listings' my168 products."""

import io

import openpyxl
import pytest
from fastapi.testclient import TestClient

from pfa_tools.api.main import create_app
from pfa_tools.integrations.my168 import client as api
from pfa_tools.tools.temu_management import catalog, store as catalog_store
from pfa_tools.tools.temu_management.shipping import service

from test_shipping import _pdf, _row, _xlsx, my168_template_xlsx

SHOP = {"key": "shop-1", "name": "Temu_TopBrand4Less_BayArea", "code": ""}
BASE = "/api/temu_management/shipping"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_store, "path", lambda: tmp_path / "temu.db")


def _sheet(rows):
    summary = [["ITEM NO.", "Product Desprition"], ["OS140-K", "Old Spice K"]]
    listing = [["#", "Temu SKU ID", "Listing", "ITEM NO.", "Pack", "Type"], *rows]
    catalog_store.sync_catalog(catalog.parse(summary, listing))
    return {l["temu_sku_id"]: l for l in catalog_store.listings()}


class FakeMy168:
    def __init__(self):
        self.products = [
            {"number": "159880157595467", "name": "OS140-K-2", "subs": [{"productNumber": "OS140-K-A", "productName": "Old Spice K", "quantity": 2}]},
        ]
        self.orders: dict[str, dict] = {}
        self.imported: list[list] = []
        self.waybills = 0
        self.confirmed: list[str] = []
        self.added: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def online_products(self):
        return self.products

    def shops(self):
        return [SHOP]

    def user_info(self):
        return {"customerId": "cust-1"}

    def product_by_number(self, number):
        if number in ("OS140-K-A", "OS140-W-A"):
            return {"id": "p-" + number, "number": number, "name": number, "items": [{"weight": 0.0954, "weightUnitCode": "kg"}]}
        return None

    def order_by_number(self, number):
        return self.orders.get(number)

    def warehouses(self):
        return [{"key": "w-nj", "name": "NJ(Heller)"}, {"key": "w-ca", "name": "CA"}]

    def paged(self, url, filter_, **kw):
        assert url == api.STOCK_PAGED and filter_["warehouseIds"] == ["w-nj", "w-ca"]
        # NJ can only ship PO-1's 2 pieces by adding wholesale to e-commerce.
        return [{"number": "OS140-K-A", "name": "Old Spice K", "sum": [
            {"warehouseName": "NJ(Heller)", "quantityAvailable": 1, "quantityWholesaleAvaialble": 120},
            {"warehouseName": "CA", "quantityAvailable": 1, "quantityWholesaleAvaialble": 0},
        ]}, {"number": "UNRELATED-A", "sum": [{"warehouseName": "CA", "quantityAvailable": 5}]}]

    def order_template(self):
        return my168_template_xlsx()

    def import_orders(self, xlsx, filename):
        wb = openpyxl.load_workbook(io.BytesIO(xlsx))
        assert "WarehouseName" in wb.sheetnames  # written into my168's template
        ws = wb["Sheet1"]
        rows = [list(r) for r in ws.iter_rows(min_row=2, values_only=True)]
        self.imported.append(rows)
        for r in rows:
            self.orders[r[2]] = {"id": "o-" + r[2], "number": r[2], "waybillId": None, "confirmTime": None, "statusName": "Wait confirm"}
        return {"failFileUrl": ""}

    def import_waybills(self, customer_id, pdfs):
        assert customer_id == "cust-1" and pdfs
        self.waybills += 1
        for o in self.orders.values():
            o["waybillId"] = "wb"

    def confirm_orders(self, ids):
        self.confirmed += ids
        for o in self.orders.values():
            if o["id"] in ids:
                o["confirmTime"] = "now"
                o["statusName"] = "Being shipped out"
        return []

    def add_online_product(self, command):
        self.added.append(command)
        self.products.append({"number": command["number"], "name": command["name"],
                              "subs": [{"productNumber": s["productNumber"], "quantity": s["quantity"]} for s in command["subs"]]})
        return {}


def test_batch_flow(monkeypatch):
    fake = FakeMy168()
    monkeypatch.setattr(service, "my168_client", lambda progress=None: fake)
    listings = _sheet([[1, "159880157595467", "OS140-K *2", "OS140-K", 2, "same *2"]])
    # The real packed size of one set (two bottles): 7 × 4 × 2 in, 6.4 oz.
    catalog_store.update_listing(listings["159880157595467"]["id"],
                                 {"length_in": 7, "width_in": 4, "height_in": 2, "weight_lb": 0, "weight_oz": 6.4})
    client = TestClient(create_app())

    report = _xlsx([
        _row("PO-1", "i1", "159880157595467", 1, state="GA"),
        _row("PO-2", "i2", "999", 1, state="CA"),
    ])
    r = client.post(f"{BASE}/batches", files={"file": ("orders.xlsx", report)})
    assert r.status_code == 200, r.text
    batch_id = r.json()["id"]
    # The label is known from the listing before my168 is read.
    assert r.json()["orders"][0]["package"]["length_in"] == 8.2

    b = service.prepare(batch_id, read_stock=True)
    assert b.missing_skus == ["999"]
    assert b.stock == {"OS140-K-A": {"NJ(Heller)": 121, "CA": 1}}
    po1 = b.order("PO-1")
    assert po1.warehouse == "NJ(Heller)"
    # 7 × 4 × 2 in + 3 cm (1.18 in) a side, to 0.1 in; 6.4 oz + 50 g (1.76 oz) → 9 oz
    assert (po1.package.length_in, po1.package.width_in, po1.package.height_in) == (8.2, 5.2, 3.2)
    assert po1.package.weight_oz == 9
    assert "999" in b.order("PO-2").package.problem

    view = client.get(f"{BASE}/batches/{batch_id}").json()
    assert view["counts"]["ready"] == 0
    assert client.get(f"{BASE}/batches/{batch_id}/purchase-list").status_code == 200

    # PO-2 can't ship: leave it out.
    client.patch(f"{BASE}/batches/{batch_id}/orders/PO-2", json={"skip": True})

    after = _xlsx([_row("PO-1", "i1", "159880157595467", 1, tracking="SPX0001", to_ship=0)])
    pdf = _pdf(["label SPX 0001", "someone else"])
    r = client.post(f"{BASE}/batches/{batch_id}/labels",
                    files={"pdf": ("labels.pdf", pdf), "report": ("after.xlsx", after)})
    view = r.json()
    assert view["counts"]["ready"] == 1 and view["unmatched_pages"] == [1]

    b = service.submit(batch_id)
    po1 = b.order("PO-1")
    assert po1.imported and po1.labeled and not po1.confirmed
    assert fake.imported[0][0][:6] == ["Temu_TopBrand4Less_BayArea", "NJ(Heller)", "PO-1", "159880157595467", 1, "SPX0001"]

    # Submitting again imports nothing twice.
    service.submit(batch_id)
    assert len(fake.imported) == 1 and fake.waybills == 1

    b = service.confirm(batch_id)
    assert b.order("PO-1").confirmed and fake.confirmed == ["o-PO-1"]


def test_orders_already_in_my168_are_marked_and_not_bought_again(monkeypatch):
    fake = FakeMy168()
    fake.orders["PO-1"] = {"id": "o-PO-1", "waybillId": "wb", "confirmTime": None, "statusName": "Wait for confirmation"}
    monkeypatch.setattr(service, "my168_client", lambda progress=None: fake)
    _sheet([[1, "159880157595467", "OS140-K *2", "OS140-K", 2, "same *2"]])
    b = service.create_batch(_xlsx([_row("PO-1", "i1", "159880157595467", 1)]), "x.xlsx")
    b = service.prepare(b.id)
    o = b.order("PO-1")
    assert o.imported and o.labeled and not o.confirmed and o.warehouse == ""
    wb = openpyxl.load_workbook(io.BytesIO(service.export.purchase_list(b)))
    assert [r[0] for ws in wb.worksheets for r in ws.iter_rows(min_row=2, values_only=True)] == []


def test_my168_products(monkeypatch):
    fake = FakeMy168()
    monkeypatch.setattr(service, "my168_client", lambda progress=None: fake)
    _sheet([
        [1, "159880157595467", "OS140-K *2", "OS140-K", 2, "same *2"],
        [2, "200000000000001", "OS140-W *3", "OS140-W", 3, "same *3"],
        [3, "200000000000002", "Unknown *1", "NOPE1", 1, "same *1"],
        [4, "200000000000003", "Bad mix", "A+B", 3, "mix"],
        [5, "", "No SKU ID yet", "OS140-K", 1, "same *1"],
    ])
    out = service.check_products()
    status = {r["sku_id"]: r["status"] for r in out["rows"]}
    assert status == {"159880157595467": "exists", "200000000000001": "missing",
                      "200000000000002": "missing", "200000000000003": "problem"}

    out = service.create_products(["200000000000001", "200000000000002"])
    assert [c["number"] for c in fake.added] == ["200000000000001"]
    assert fake.added[0]["name"] == "OS140-W-3" and fake.added[0]["onlineShopId"] == "shop-1"
    failed = [r for r in out["results"] if not r["ok"]]
    assert [r["sku_id"] for r in failed] == ["200000000000002"] and "NOPE1-A" in failed[0]["message"]
    status = {r["sku_id"]: r["status"] for r in out["rows"]}
    assert status["200000000000001"] == "exists"


class SlowLabels(FakeMy168):
    """my168 attaches the uploaded label only on the second look."""

    def __init__(self):
        super().__init__()
        self.looks_after_upload = 0

    def import_waybills(self, customer_id, pdfs):
        self.waybills += 1
        self.uploaded = True

    def order_by_number(self, number):
        o = self.orders.get(number)
        if o and getattr(self, "uploaded", False):
            self.looks_after_upload += 1
            if self.looks_after_upload >= 2:
                o["waybillId"] = "wb"
        return o


def test_a_label_attached_a_little_later_is_waited_for(monkeypatch):
    fake = SlowLabels()
    monkeypatch.setattr(service, "my168_client", lambda progress=None: fake)
    monkeypatch.setattr(service, "LABEL_CHECK_SECONDS", 0)
    listings = _sheet([[1, "159880157595467", "OS140-K *2", "OS140-K", 2, "same *2"]])
    catalog_store.update_listing(listings["159880157595467"]["id"],
                                 {"length_in": 7, "width_in": 4, "height_in": 2, "weight_lb": 0, "weight_oz": 6.4})
    b = service.create_batch(_xlsx([_row("PO-1", "i1", "159880157595467", 1, state="GA")]), "x.xlsx")
    b = service.prepare(b.id, read_stock=True)
    assert b.order("PO-1").warehouse == "NJ(Heller)"
    service.attach_labels(b.id, _pdf(["label SPX 0001"]),
                          _xlsx([_row("PO-1", "i1", "159880157595467", 1, tracking="SPX0001", to_ship=0)]))
    b = service.submit(b.id)
    o = b.order("PO-1")
    assert o.imported and o.labeled and o.error == ""
    assert any("waybill import" in line for line in b.log)
    # Reading my168 again later keeps the warehouse it went in with.
    b = service.prepare(b.id)
    assert b.order("PO-1").warehouse == "NJ(Heller)" and b.order("PO-1").warehouse_note == "已在 my168"
