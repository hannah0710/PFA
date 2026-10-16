"""Target-warehouse changes: from the log + the warehouse seen at each pull."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from transit_helpers import box, days, hit, line, snapshot

from pfa_tools.api.main import create_app
from pfa_tools.tools.transit import runs
from pfa_tools.tools.transit.history import Point, Track
from pfa_tools.tools.transit.models import Change
from pfa_tools.tools.transit.moves import build_moves
from pfa_tools.tools.transit.settings import Settings
from pfa_tools.tools.transit.sources.live import build, is_warehouse_change

S = Settings()
T0 = datetime(2026, 10, 15, 14, 13, tzinfo=timezone(timedelta(hours=-7)))  # a pull
T1 = T0 + timedelta(minutes=22)  # the change (14:35)
NOW = T0 + timedelta(minutes=28)  # this pull


def _snap(containers, at=NOW):
    s = snapshot(containers)
    s.pulled_at = at
    return s


def _hist(c, *points, run_id="none"):
    return {c.id: Track(shipment=c.shipment, points=[Point(at=t, warehouse=w, run_id=run_id) for t, w in points])}


def _changed(c, *at):
    c.changes = [Change(at=t, operator="HELEN", description="Transportation Target Warehouse Change") for t in at]
    return c


def test_log_wording_both_languages():
    assert is_warehouse_change("Transportation Target Warehouse Change")
    assert is_warehouse_change("运输目标仓库变更")
    assert not is_warehouse_change("Modify the expected arrival date of the transfer order to(10-16-2026)")


def test_from_and_to_come_from_the_pulls_around_the_change():
    c = _changed(box(days(1), warehouse="Ethel"), T1)
    [m] = build_moves(_snap([c]), _hist(c, (T0, "Heller")), S)
    assert (m.from_warehouse, m.to_warehouse, m.operator) == ("Heller", "Ethel", "HELEN")


def test_unknown_from_when_no_pull_before_and_first_assignment_skipped():
    c = _changed(box(days(1), warehouse="Ethel"), T1)
    [m] = build_moves(_snap([c]), {}, S)
    assert (m.from_warehouse, m.to_warehouse) == ("", "Ethel")

    assigned = _changed(box(days(1), warehouse="Ethel"), T1)
    assert build_moves(_snap([assigned]), _hist(assigned, (T0, "")), S) == []
    same = _changed(box(days(1), warehouse="Ethel"), T1)  # changed and back
    assert build_moves(_snap([same]), _hist(same, (T0, "Ethel")), S) == []


def test_two_changes_between_pulls_one_move_with_the_earlier_listed():
    c = _changed(box(days(1), warehouse="Vernon 2640"), T1, T1 + timedelta(minutes=1))
    [m] = build_moves(_snap([c]), _hist(c, (T0, "Heller")), S)
    assert (m.from_warehouse, m.to_warehouse) == ("", "Vernon 2640")
    assert [(e.from_warehouse, e.to_warehouse) for e in m.earlier] == [("Heller", "")]


def test_old_changes_dropped():
    c = _changed(box(days(1), warehouse="Ethel"), NOW - timedelta(days=S.move_days + 1))
    assert build_moves(_snap([c]), {}, S) == []


def test_orders_sides_and_locks_released():
    old_order = hit("1", ship=days(2))  # an older pull: no warehouse recorded
    new_order = hit("2", ship=days(5))
    new_order.warehouse = "Ethel"
    before = box(days(1), warehouse="Heller", lines=[line("A", 100, locked=40)], orders=[old_order])
    now = _changed(box(days(1), warehouse="Ethel", lines=[line("A", 100, locked=10)], orders=[new_order]), T1)
    now.id = before.id
    run_id = runs.save(_snap([before], T0 - timedelta(hours=3)))  # the pull before the change
    [m] = build_moves(_snap([now]), _hist(now, (T0, "Heller"), run_id=run_id), S)
    assert [(o.order_number, o.side, o.still_locked) for o in m.orders] == [("1", "from", False), ("2", "to", True)]
    assert [(l.item, l.locked, l.locked_before) for l in m.lines] == [("A", 10, 40)]


def test_build_reads_logs_and_containers_that_left_the_list():
    row = {"id": "c9", "systemNumber": "CQ9", "containerNumber": "OOLU9967262", "status": 30, "statusName": "Arrived",
           "toWarehouseId": "w2", "toWarehouseName": "Ethel", "deliveryDate": "2026-10-16T00:00:00.000+08:00"}
    raw = {
        "as_of": "2026-10-16", "pulled_at": NOW.isoformat(), "transport_orders": [], "others": [row],
        "logs": {"c9": [{"operationTime": "2026-10-16T05:35:15.000+08:00", "operatorName": "HELEN",
                         "description": "Transportation Target Warehouse Change"}]},
        "product_locks": {"w1|p1": [{"id": "o1", "number": "77", "customerName": "Five Below"}]},
        "expected_subs": {"o1|p1": [{"orderNumber": "77", "productNumber": "A", "transportOrderId": "c9",
                                     "transportLockedQuantity": 12}]},
        "warehouse_names": {"w1": "Heller"},
    }
    snap = build(raw)
    assert snap.containers == [] and snap.others[0].container == "OOLU9967262"
    c = snap.others[0]
    assert c.changes[0].at == T1 + timedelta(seconds=15) and c.orders[0].warehouse == "Heller"


def test_result_lists_moves_and_flags_them(tmp_path):
    client = TestClient(create_app(frontend=tmp_path / "no-build"))
    o = hit("5", ship=days(2))
    o.warehouse = "Heller"
    c = _changed(box(days(1), warehouse="Ethel", orders=[o]), T1)
    s = _snap([c])
    s.moves = build_moves(s, _hist(c, (T0, "Heller")), S)
    run_id = runs.save(s)
    r = client.get("/api/transit/result", params={"run": run_id}).json()
    assert r["summary"]["moves"] == 1 and r["moves"][0]["from_warehouse"] == "Heller"
    moved = [i for i in r["issues"] if i["group"] == "moved"]
    assert moved[0]["severity"] == "high" and "Heller → Ethel" in moved[0]["title"]
    assert client.get("/api/transit/export", params={"run": run_id}).status_code == 200


def test_history_keeps_changes_and_last_seen(tmp_path):
    from pfa_tools.tools.transit.history import _add

    c = box(days(1), warehouse="Heller")
    h = {}
    for i, wh in enumerate(["Heller", "Heller", "Heller", "Ethel", "Ethel"]):
        c.warehouse = wh
        _add(h, T0 + timedelta(hours=i), f"r{i}", [c])
    assert [(p.warehouse, p.run_id) for p in h[c.id].points] == [
        ("Heller", "r0"), ("Heller", "r2"), ("Ethel", "r3"), ("Ethel", "r4")]
    assert h[c.id].before(T0 + timedelta(hours=2, minutes=30)).run_id == "r2"


def test_released_order_shows_where_it_is_locked_now():
    o = hit("17937", ship=days(-14))
    o.item = "89984"
    before = box(days(1), warehouse="Ethel", orders=[o])
    run_id = runs.save(_snap([before], T0 - timedelta(hours=5)))
    now = _changed(box(days(1), warehouse="Heller"), T1)
    now.id = before.id
    other = box(days(5), warehouse="Ethel", orders=[o.model_copy()])
    other.loading_order, other.container = "2026United-154", "CSNU5708501"
    [m] = build_moves(_snap([now, other]), _hist(now, (T0, "Ethel"), run_id=run_id), S)
    [x] = m.orders
    assert x.relocked_quantity == 10
    assert (x.side, x.still_locked, x.relocked_to, x.relocked_eta) == (
        "from", False, "2026United-154 · CSNU5708501", days(5))


def test_relock_counts_only_the_gain_on_a_container_that_already_held_some():
    def lock(qty):
        o = hit("18383", ship=days(5))
        o.item, o.quantity = "89212", qty
        return o

    moved_then = box(days(1), warehouse="Ethel", orders=[lock(1968)])
    other_then = box(days(9), warehouse="Ethel", orders=[lock(6120)])
    run_id = runs.save(_snap([moved_then, other_then], T0 - timedelta(hours=7)))
    moved_now = _changed(box(days(1), warehouse="Heller"), T1)
    moved_now.id = moved_then.id
    other_now = box(days(9), warehouse="Ethel", orders=[lock(8088)])
    other_now.id, other_now.loading_order = other_then.id, "2026United-182"
    [m] = build_moves(_snap([moved_now, other_now]), _hist(moved_now, (T0, "Ethel"), run_id=run_id), S)
    [x] = m.orders
    assert (x.relocked_to.split(" · ")[0], x.relocked_quantity, x.quantity) == ("2026United-182", 1968, 1968)


def test_lock_rows_kept_and_attached_to_a_released_order():
    from pfa_tools.tools.transit.models import OrderLock

    o = hit("18938", ship=days(-11))
    o.item, o.quantity = "89984", 8400
    before = box(days(1), warehouse="Ethel", orders=[o])
    run_id = runs.save(_snap([before], T0 - timedelta(hours=9)))
    now = _changed(box(days(1), warehouse="Heller"), T1)
    now.id = before.id
    snap = _snap([now])
    snap.order_locks = [OrderLock(order_number="18938", item="89984", warehouse="Ethel", status="Abnormal",
                                  ordered=8400, locked=8400, locked_transit=1776)]
    [m] = build_moves(snap, _hist(now, (T0, "Ethel"), run_id=run_id), S)
    [x] = m.orders
    assert (x.still_locked, x.now.status, x.now.on_hand, x.now.locked_transit) == (False, "Abnormal", 6624, 1776)


def test_build_keeps_order_lock_rows_with_their_sku():
    raw = {
        "as_of": "2026-10-16", "pulled_at": NOW.isoformat(),
        "transport_orders": [{"id": "c1", "containerNumber": "CSNU5708501", "toWarehouseId": "w1", "toWarehouseName": "Ethel"}],
        "subs": {"c1": [{"productId": "p1", "number": "89984", "quantityTotal": 48000}]},
        "product_locks": {"w1|p1": [{"id": "o1", "number": "18938", "statusName": "Abnormal", "quantityTotal": 8400,
                                     "quantityLock": 8400, "quantityExpectedLock": 1776}]},
    }
    [l] = build(raw).order_locks
    assert (l.order_number, l.item, l.warehouse, l.status, l.on_hand) == ("18938", "89984", "Ethel", "Abnormal", 6624)
