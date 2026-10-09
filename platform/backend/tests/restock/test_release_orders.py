"""Which lock stock orders a release comes out of."""

from pfa_tools.tools.restock import release_orders
from pfa_tools.tools.restock.models import Decision


def rel(sku, pid, wh, qty):
    return Decision(sku=sku, product_id=pid, action="RELEASE_LOCK", from_warehouse=wh, quantity=qty)


def order(oid, number, when, wh="Ethel", status="Confirmed"):
    return {"id": oid, "number": number, "orderTime": f"{when}T10:00:00.000+08:00", "warehouseName": wh, "statusName": status}


def line(pid, total, transferred, number="89156", expected=False, shipped=0, returned=0):
    return {"productId": pid, "number": number, "quantityTotal": total, "quantityTransfer": transferred,
            "quantityShipped": shipped, "quantityReturn": returned, "quantityLock": None,
            "isExpectedLock": expected}


RAW = {
    "codes": {"89156": {"orders": ["o2", "o1", "o3"]}},
    "orders": {
        "o1": order("o1", "59001", "2026-09-01"),
        "o2": order("o2", "59050", "2026-09-12"),
        "o3": order("o3", "59099", "2026-08-01", wh="Vernon 2640"),
    },
    "lines": {
        "o1": [line("w1", 480, 240)],  # 240 releasable
        "o2": [line("w1", 600, 0), line("w1", 120, 120)],  # 600 releasable over two lines
        "o3": [line("w1", 9999, 0)],  # other warehouse
    },
}
WHOLESALE = {"r1": "w1"}
CODE = lambda d: "89156"


def test_the_oldest_order_at_that_warehouse_goes_first():
    d = rel("89156-A", "r1", "NJ(Ethel)", 480)
    plan = release_orders.allocate([d], RAW, WHOLESALE, CODE)[id(d)]
    assert [(s.order, s.take, s.releasable) for s in plan.sources] == [("59001", 240, 240), ("59050", 240, 600)]
    assert plan.short == 0
    assert release_orders.describe(plan) == "释放订单：#59001（09-01）240 件；#59050（09-12）240 件"


def test_releases_of_one_product_share_the_orders():
    a = rel("89156-A", "r1", "NJ(Ethel)", 600)
    b = rel("89156-A", "r1", "NJ(Ethel)", 600)
    plans = release_orders.allocate([a, b], RAW, WHOLESALE, CODE)
    assert sum(s.take for s in plans[id(a)].sources) == 600
    assert [(s.order, s.take) for s in plans[id(b)].sources] == [("59050", 240)]
    assert plans[id(b)].short == 360
    assert "还差 360 件" in release_orders.describe(plans[id(b)])


def test_a_code_not_looked_up_says_so():
    d = rel("12345-A", "r9", "CA", 100)
    plan = release_orders.allocate([d], RAW, WHOLESALE, lambda d: "12345")[id(d)]
    assert not plan.searched and "还没查锁货单" in release_orders.describe(plan)


def test_nothing_releasable_left():
    raw = {**RAW, "lines": {"o1": [line("w1", 240, 240)], "o2": [], "o3": []}}
    d = rel("89156-A", "r1", "NJ(Ethel)", 240)
    plan = release_orders.allocate([d], raw, WHOLESALE, CODE)[id(d)]
    assert release_orders.describe(plan) == "释放订单：没有找到还有可释放锁定的锁货单"


def test_held_is_total_less_transferred_shipped_and_returned():
    """10-09: order 40069, 31101 — 总数量 120, 已调拨 96 → 24 still locked."""
    assert release_orders.releasable(line("w", 120, 96)) == 24
    assert release_orders.releasable(line("w", 120, 96, shipped=10, returned=4)) == 10
    assert release_orders.releasable(line("w", 72, 72)) == 0


def test_expected_and_on_hand_locks_are_kept_apart():
    raw = {
        "codes": {"89156": {"orders": ["o1"]}},
        "orders": {"o1": order("o1", "59001", "2026-09-01")},
        "lines": {"o1": [line("w1", 300, 0), line("w1", 500, 0, expected=True)]},
    }
    exp = Decision(sku="89156-A", product_id="r1", action="RELEASE_LOCK", from_warehouse="NJ(Ethel)",
                   quantity=400, source_pool="locked-expected")
    local = Decision(sku="89156-A", product_id="r1", action="RELEASE_LOCK", from_warehouse="NJ(Ethel)",
                     quantity=400, source_pool="locked-local")
    plans = release_orders.allocate([exp, local], raw, WHOLESALE, CODE)
    assert release_orders.describe(plans[id(exp)]) == "释放订单：#59001（09-01，期货）400 件"
    assert plans[id(local)].short == 100


def test_a_transfer_lock_is_not_in_lock_stock_orders():
    d = Decision(sku="89156-A", product_id="r1", action="RELEASE_LOCK", from_warehouse="NJ(Ethel)",
                 quantity=100, source_pool="locked-transfer")
    plan = release_orders.allocate([d], RAW, WHOLESALE, CODE)[id(d)]
    assert "调拨锁定" in release_orders.describe(plan)
