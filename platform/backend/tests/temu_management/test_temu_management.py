import io

import openpyxl
import pytest
from fastapi.testclient import TestClient

from pfa_tools.tools.temu_management import catalog, compute, source, store
from pfa_tools.tools.temu_management.settings import Settings


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "path", lambda: tmp_path / "temu.db")


def _workbook() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Batch", "ITEM NO.", "Product Desprition", "PIC", "Brand"])
    ws.append([1, "DBW550GE", "Dove Body Wash GE", None, "Dove"])
    ws.append([None, "DBW550PL", "Dove Body Wash PL", None, "Dove"])
    ws.append([None, "OS140-W", "Old Spice W", None, "Old Spice"])
    ls = wb.create_sheet("Listing")
    ls.append(["batch", "#", "Temu SKU ID", "Listing", "ITEM NO.", "PIC", "Brand", "Pack", "x", "x", "x", "x", "Type"])
    ls.append([1, 1, 173349175097285, "Dove GE *3", "DBW550GE", None, "Dove", 3, None, None, None, None, "same *3"])
    ls.append([None, 2, None, "Dove Mix", "DBW550GE+DBW550PL", None, "Dove", 2, None, None, None, None, "mix *2"])
    ls.append([None, 3, None, "OS mix", "OS140-W + DBW550PL*2", None, "x", 8, None, None, None, None, "mix *8"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --- catalog ------------------------------------------------------------------------


@pytest.mark.parametrize("item,pack,want", [
    ("FB60818", 6, [("FB60818", 6)]),
    ("A+B+C", 3, [("A", 1), ("B", 1), ("C", 1)]),
    ("A*2 + B*2 + C*2", 6, [("A", 2), ("B", 2), ("C", 2)]),
    # 'W + R + L + K*2' with pack 8: the pack splits evenly over the parts.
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


def test_read_workbook():
    wb = catalog.read(_workbook())
    assert [p.sku for p in wb.products] == ["DBW550GE", "DBW550PL", "OS140-W"]
    assert wb.listings[0].temu_sku_id == "173349175097285"
    assert wb.listings[1].batch == 1  # carried down from the row above
    assert [(c.sku, c.units) for c in wb.listings[1].components] == [("DBW550GE", 1), ("DBW550PL", 1)]
    # 1 + 2 ≠ 8, but 8 splits evenly over the two parts.
    assert [(c.sku, c.units) for c in wb.listings[2].components] == [("OS140-W", 4), ("DBW550PL", 4)]


def test_read_rejects_a_workbook_without_the_sheets():
    wb = openpyxl.Workbook()
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(catalog.CatalogError):
        catalog.read(buf.getvalue())


# --- store ----------------------------------------------------------------------------


def test_reimport_keeps_what_people_entered():
    store.import_workbook(catalog.read(_workbook()))
    store.update_listing(1, {"length_in": 5.5, "width_in": "3", "height_in": 2, "weight_lb": 1, "weight_oz": 4,
                             "alive": False, "note": "box A"})
    out = store.import_workbook(catalog.read(_workbook()))
    assert out["new_listings"] == 0 and out["updated_listings"] == 3
    l = store.listing(1)
    assert (l["length_in"], l["width_in"], l["height_in"], l["weight_lb"], l["weight_oz"]) == (5.5, 3.0, 2.0, 1.0, 4.0)
    assert l["alive"] is False and l["note"] == "box A"


def test_edits_are_logged_once_per_change():
    store.import_workbook(catalog.read(_workbook()))
    store.update_listing(1, {"length_in": 5})
    store.update_listing(1, {"length_in": 5})  # no change, no entry
    store.update_listing(1, {"length_in": None, "alive": False})
    edits = store.edits(1)
    assert [(e["field"], e["old"], e["new"]) for e in reversed(edits)] == [
        ("length_in", None, "5.0"), ("length_in", "5.0", None), ("alive", "1", "0"),
    ]


def test_update_rejects_unknown_fields_and_negatives():
    store.import_workbook(catalog.read(_workbook()))
    with pytest.raises(ValueError):
        store.update_listing(1, {"name": "x"})
    with pytest.raises(ValueError):
        store.update_listing(1, {"weight_lb": -1})
    with pytest.raises(KeyError):
        store.update_listing(99, {"note": "x"})


# --- source ---------------------------------------------------------------------------


def _report_row(retail, number, sums, avg=0.0, case=12):
    return {
        "productNumber": retail, "productEnglishName": retail, "caseRate": case,
        "quantitySalePast7": avg * 7, "quantitySalePast30": avg * 30,
        "quantitySaleAveragePast7": avg, "quantitySaleAveragePast30": avg,
        "sums": [{"warehouseName": w, "number": number, **v} for w, v in sums.items()],
    }


def test_belongs_matches_the_wholesale_number_not_a_longer_sku():
    row = _report_row("OS140-W-A", "OS140-W", {"CA": {}})
    assert source.belongs(row, "OS140-W")
    assert not source.belongs(_report_row("OS140-WX-A", "OS140-WX", {"CA": {}}), "OS140-W")


def test_stock_rows_count_pending_locks():
    row = _report_row("X-A", "X", {"NJ(Ethel)": {
        "quantityAvailable": 10, "quantityBookingWaitReceive": 5, "quantityWholesaleAvaialble": 100,
        "quantityOwnOrderLock": 3, "quantityOwnWaitAuditOrderLock": 2,
    }})
    [r] = source.stock_rows("X", row)
    assert r["retail_on_hand"] == 10 and r["retail_booking_incoming"] == 5
    assert r["wholesale_on_hand"] == 100 and r["wholesale_locked"] == 5


# --- compute --------------------------------------------------------------------------


def _cell(**kw):
    out = {k: 0.0 for k in store.STOCK_FIELDS}
    out.update(kw)
    out["retail_incoming"] = out["retail_booking_incoming"] + out["retail_transfer_incoming"]
    return out


def test_merge_sums_retail_and_takes_wholesale_once():
    rows = [
        {"sku": "X", "retail_sku": "X-A", "warehouse": "CA", "retail_on_hand": 5, "wholesale_on_hand": 100},
        {"sku": "X", "retail_sku": "X-B", "warehouse": "CA", "retail_on_hand": 7, "wholesale_on_hand": 100},
    ]
    merged = compute.merge_warehouses(rows)
    assert merged["X"]["CA"]["retail_on_hand"] == 12
    assert merged["X"]["CA"]["wholesale_on_hand"] == 100


def test_regions():
    regions = compute.by_region({"NJ(Ethel)": _cell(retail_on_hand=1), "NJ(Heller)": _cell(retail_on_hand=2),
                                 "CA": _cell(retail_on_hand=4), "CAD": _cell(retail_on_hand=8)})
    assert regions["NJ"]["retail_on_hand"] == 3 and regions["CA"]["retail_on_hand"] == 4


def test_suggest_wholesale_first_then_transfer_then_purchase():
    s = Settings(target_days=30, low_days=14, nj_share=50, whole_cases=True)
    # 10/day → 5/day per region → target 150, floor 70.
    regions = {
        "NJ": _cell(retail_on_hand=20, wholesale_on_hand=48),
        "CA": _cell(retail_on_hand=400, wholesale_on_hand=0),
    }
    actions = compute.suggest(regions, 10, 12, s)
    assert [(a["kind"], a["region"], a["qty"]) for a in actions] == [
        ("to_retail", "NJ", 48),           # all NJ wholesale (4 cases)
        ("transfer", "NJ", 84),            # CA spare retail 250 → the remaining 82, up to 7 cases
    ]


def test_suggest_purchase_when_nothing_is_spare():
    s = Settings(target_days=30, low_days=14, nj_share=100)
    regions = {"NJ": _cell(retail_on_hand=0), "CA": _cell()}
    actions = compute.suggest(regions, 2, 12, s)
    assert [(a["kind"], a["qty"]) for a in actions] == [("purchase", 60)]


def test_suggest_nothing_without_demand_unless_a_minimum_is_set():
    regions = {"NJ": _cell(), "CA": _cell()}
    assert compute.suggest(regions, 0, 12, Settings()) == []
    actions = compute.suggest(regions, 0, 12, Settings(min_retail_pcs=24))
    assert {a["region"] for a in actions} == {"NJ", "CA"}


def test_compute_listing_capacity_and_status():
    store.import_workbook(catalog.read(_workbook()))
    store.update_listing(3, {"alive": False})
    stock = [
        {"sku": "DBW550GE", "retail_sku": "DBW550GE-A", "warehouse": "NJ(Ethel)", "retail_on_hand": 10, "wholesale_on_hand": 120},
        {"sku": "DBW550PL", "retail_sku": "DBW550PL-A", "warehouse": "NJ(Heller)", "retail_on_hand": 4},
        {"sku": "OS140-W", "retail_sku": "OS140-W-A", "warehouse": "CA", "retail_on_hand": 1},
    ]
    store.save_pull(stock, [], 3, 3, 3, [])
    out = compute.compute(store.pull(), store.products(), store.listings(), Settings())
    by_no = {l["listing_no"]: l for l in out["listings"]}
    assert by_no[1]["capacity"]["NJ"] == {"retail": 3, "with_wholesale": 43}
    assert by_no[2]["capacity"]["NJ"]["retail"] == 4  # min(10, 4)
    statuses = {r["sku"]: r["status"] for r in out["skus"]}
    # OS140-W is only in listing 3, which is not live.
    assert statuses["OS140-W"] == "inactive"
    assert statuses["DBW550GE"] == "ok"


# --- api ------------------------------------------------------------------------------


def test_api_import_edit_and_result():
    from pfa_tools.api.main import create_app

    client = TestClient(create_app())
    assert client.post("/api/temu_management/fetch").status_code == 400  # nothing imported yet
    res = client.post("/api/temu_management/import", content=_workbook(),
                      headers={"Content-Type": "application/octet-stream"})
    assert res.status_code == 200 and res.json()["listings"] == 3
    res = client.patch("/api/temu_management/listings/2", json={"weight_lb": 2, "weight_oz": 8, "alive": False})
    assert res.status_code == 200 and res.json()["alive"] is False
    assert client.patch("/api/temu_management/listings/2", json={"weight_lb": -2}).status_code == 422
    out = client.get("/api/temu_management/result").json()
    l2 = next(l for l in out["listings"] if l["listing_no"] == 2)
    assert l2["weight_total_lb"] == 2.5
    assert out["pull"] is None and all(r["status"] == "missing" for r in out["skus"])
    assert len(client.get("/api/temu_management/listings/2/edits").json()) == 3
    assert client.get("/api/temu_management/export").status_code == 200
    assert client.post("/api/temu_management/import", content=b"nope").status_code == 400


# --- fetch (fake client) --------------------------------------------------------------


class _FakeClient:
    def __init__(self, rows, honours_number):
        self.rows, self.honours_number, self.requests = rows, honours_number, 0

    def __call__(self, token, concurrency=6):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def default_filter(self, url):
        return {"existingSales": True, "number": ""}

    def paged(self, url, filter_, **kw):
        self.requests += 1
        assert filter_["existingSales"] is False
        want = filter_.get("number")
        if want and self.honours_number:
            return [r for r in self.rows if want in r["productNumber"]]
        return [] if want else list(self.rows)

    def map(self, fn, items, progress=None):
        return [fn(i) for i in items]


@pytest.mark.parametrize("honours_number", [True, False])
def test_fetch_matches_rows_either_way(monkeypatch, honours_number):
    rows = [
        _report_row("X-A", "X", {"CA": {"quantityAvailable": 3}}, avg=1),
        _report_row("XY-A", "XY", {"NJ(Ethel)": {"quantityAvailable": 5}}),
    ]
    fake = _FakeClient(rows, honours_number)
    monkeypatch.setattr(source, "PfaClient", fake)
    monkeypatch.setattr(source.tokens, "get", lambda: "token")
    out = source.fetch(["X", "XY", "NOPE"])
    assert out["missing"] == ["NOPE"]
    assert sorted((r["sku"], r["warehouse"], r["retail_on_hand"]) for r in out["stock"]) == [
        ("X", "CA", 3.0), ("XY", "NJ(Ethel)", 5.0),
    ]
