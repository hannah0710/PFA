"""Wait Auditing orders in scope, and orders served by item from arrived containers."""

from datetime import date, timedelta

from helpers import AS_OF, line, lock, order, snapshot

from pfa_tools.tools.fulfillment import classify, containers, pickup, scope
from pfa_tools.tools.fulfillment.compute import compute
from pfa_tools.tools.fulfillment.models import TransitContainer, TransitLine
from pfa_tools.tools.fulfillment.settings import SORT_SHIP_DATE, Settings

WA = "Wait Auditing"


def wa(number, ship, lines, **kw):
    return order(number, ship, lines, status=WA, **kw)


def box(container, loading, eta, *items):
    """An overseas container headed here: (item, pieces, locked[, customer order])."""
    return TransitContainer(
        container=container, loading_order=loading, eta=eta, status="In Transit",
        lines=[TransitLine(product_id=f"p-{i[0]}", item=i[0], pieces=i[1], locked=i[2],
                           customer_order=i[3] if len(i) > 3 else "") for i in items],
    )


# --- scope --------------------------------------------------------------------------


def test_wait_auditing_orders_come_in_unless_long_overdue():
    s = Settings()
    fresh = wa("1", AS_OF - timedelta(days=14), [])
    stale = wa("2", AS_OF - timedelta(days=15), [])
    assert scope.why_out(fresh, AS_OF, s) is None
    assert scope.why_out(stale, AS_OF, s) == scope.OUT_WAIT_AUDIT_OVERDUE


def test_big_customers_only_switch_is_off_by_default():
    shop = wa("1", AS_OF, [], customer="Comfortzone US LLC")
    assert scope.why_out(shop, AS_OF, Settings()) is None
    on = Settings(wait_audit_big_customers_only=True)
    assert scope.why_out(shop, AS_OF, on) == scope.OUT_WAIT_AUDIT_NOT_BIG
    assert scope.why_out(wa("2", AS_OF, [], customer="Burlington"), AS_OF, on) is None


def test_wait_auditing_can_be_switched_off():
    assert scope.why_out(wa("1", AS_OF, []), AS_OF, Settings(include_wait_audit=False)) == scope.OUT_NO_WAIT_AUDIT


def test_confirmed_orders_get_free_stock_before_wait_auditing_ones():
    early_wa = wa("1", AS_OF - timedelta(days=3), [line("x", 10, free=10)])
    late_confirmed = order("2", AS_OF + timedelta(days=5), [line("x", 10, free=10)])
    c = classify.classify([early_wa, late_confirmed])
    assert c.tier == {"2": "B", "1": "C"}


# --- by item ------------------------------------------------------------------------


def _match(orders, transit=(), locks=()):
    c = classify.classify(orders)
    return containers.match(orders, c, list(locks), [], containers.ArrivedList(), AS_OF,
                            grace_days=7, transit=list(transit))


def test_a_line_locked_on_nothing_is_served_by_an_arrived_container_by_item():
    """10-19: 88561 / 88563 (Wait Auditing) wait on DT-DC69304 in MT-175 (unlocked)."""
    o = wa("88561", AS_OF, [line("DT-DC69304", 1200)])
    m = _match([o], [box("MSNU7307302", "2026MT-175", date(2026, 10, 2), ("DT-DC69304", 117720, 0, "11317"))])
    assert m.status == {"88561": containers.READY}
    assert m.lines[0].state == containers.LINE_BY_ITEM
    assert m.needs["88561"] == {"MT-175"} and ("88561", "MT-175") in m.by_item


def test_only_unlocked_pieces_are_used_once_and_confirmed_orders_first():
    first_wa = wa("1", AS_OF - timedelta(days=5), [line("x", 60)])
    confirmed = order("2", AS_OF + timedelta(days=5), [line("x", 60)])
    m = _match([first_wa, confirmed], [box("ABCU1234567", "MT-1", AS_OF, ("x", 200, 100))])
    assert m.status["2"] == containers.READY  # confirmed served first from the 100 unlocked
    assert m.status["1"] == containers.WAITING  # only 40 left: not enough, not taken


def test_a_container_not_yet_arrived_cannot_serve_by_item():
    o = wa("1", AS_OF, [line("x", 10)])
    m = _match([o], [box("ABCU1234567", "MT-9", AS_OF + timedelta(days=30), ("x", 100, 0))])
    assert m.status["1"] == containers.WAITING


def test_lock_matching_is_unchanged_and_wins():
    o = order("1", AS_OF, [line("x", 10, lock=10, expected=10)])
    m = _match([o], [box("ABCU1234567", "MT-1", AS_OF, ("x", 100, 0))], [lock("1", "x", 10, loading="MT-2")])
    assert m.lines[0].state == containers.LINE_COVERED and m.needs["1"] == {"MT-2"}


def test_by_item_orders_put_their_container_in_the_pickup_order():
    o = wa("88561", AS_OF, [line("DT-DC69304", 1200)], agent="43034", customer="Comfortzone US LLC")
    snap = snapshot([o])
    snap.transit = [box("MSNU7307302", "2026MT-175", date(2026, 10, 2), ("DT-DC69304", 117720, 0, "11317"))]
    r = compute(snap, Settings(pickup_sort=SORT_SHIP_DATE))
    row = r["pickup"][0]
    assert (row["kind"], row["container"]) == (pickup.KIND_PICK, "MSNU7307302")
    assert row["order_lines"] == ["Ship 10/08 / Cancel — 88561 @43034 Comfortzone US LLC 【待审核】 【按货号匹配，需锁货】"]
    assert r["summary"]["wait_audit"] == 1


def test_a_container_nobody_needs_is_listed_last_with_what_it_carries():
    snap = snapshot([order("1", AS_OF, [line("y", 10, lock=10)])])
    snap.transit = [box("MSNU7307302", "2026MT-175", date(2026, 10, 2), ("DT-DC69304", 117720, 0, "11317"))]
    r = compute(snap, Settings())
    idle = [p for p in r["pickup"] if p["kind"] == pickup.KIND_IDLE]
    assert [p["container"] for p in idle] == ["MSNU7307302"]
    assert idle[0]["contents_text"] == "DT-DC69304 117,720 件 · 客户订单 11317"


def test_a_wait_auditing_b_order_says_to_lock_after_confirming():
    r = compute(snapshot([wa("1", AS_OF, [line("x", 10, free=20)])]), Settings())
    assert r["ready_now"][0]["lock_note"] == "需确认后再锁货" and r["ready_now"][0]["wait_audit"]


def test_a_pull_reads_order_status_and_the_containers_headed_here():
    from pfa_tools.tools.fulfillment.sources import live

    raw = {
        "pulled_at": "2026-10-19T12:00:00-07:00", "as_of": "2026-10-19", "warehouse": "Vernon 2640",
        "warehouse_id": "w", "lock_rows": [{"number": "100"}],
        "details": {
            "o1": {"order": {"id": "o1", "number": "88561", "externalNumber": "@43034", "statusName": "Wait Auditing",
                             "expectedDate": "2026-10-20T00:00:00", "customerName": "Comfortzone US LLC",
                             "subs": [{"productId": "p1", "number": "DT-DC69304", "quantityTotal": 1200}]}},
        },
        "transit": [{"id": "t1", "systemNumber": "CQ20260901037001", "containerNumber": "MSNU7307302 ",
                     "orderNumber": "2026MT-175", "deliveryDate": "2026-10-02T00:00:00", "statusName": "In Transit"}],
        "transit_subs": {"t1": [
            {"productId": "p1", "number": "DT-DC69304", "quantityTotal": 100000, "quantityLock": 0, "orderNumber": "11317"},
            {"productId": "p1", "number": "DT-DC69304", "quantityTotal": 17720, "quantityLock": 0, "orderNumber": "11317"},
        ]},
    }
    snap = live.build(raw)
    assert snap.orders[0].wait_audit and snap.orders[0].agent_no == "43034"
    assert snap.confirmed_numbers == ["100"]
    t = snap.transit[0]
    assert (t.container, t.loading_order, str(t.eta)) == ("MSNU7307302", "2026MT-175", "2026-10-02")
    assert [(l.item, l.pieces, l.unlocked, l.customer_order) for l in t.lines] == [("DT-DC69304", 117720, 117720, "11317")]


# --- diff ---------------------------------------------------------------------------


def test_waiting_orders_still_waiting_are_not_gone():
    prev = snapshot([order("1", AS_OF, [line("x", 1, lock=1)]), wa("2", AS_OF, []), wa("3", AS_OF, [])])
    # 2 is still waiting (now past the waiting range, so not among the orders);
    # 3 and 1 have left both lists.
    cur = snapshot([], confirmed=[])
    cur.wait_audit_numbers = ["2"]
    r = compute(cur, Settings(), previous=prev)
    assert [o["number"] for o in r["diff"]["gone"]] == ["1", "3"]


def test_stale_lock_without_container_or_loading_order_does_not_break():
    from helpers import lock as clock
    o = order("44675", AS_OF, [line("61307", 2016, lock=2016, expected=2016)])
    old = clock("44675", "61307", 2016, eta=AS_OF - timedelta(days=400))  # no container, no loading order
    r = compute(snapshot([o], [old]), Settings())
    assert r["c_orders"][0]["lines"][0]["stale"] == []
    assert [s["order"] for s in r["anomalies"]["stale_locks"]] == ["44675"]
