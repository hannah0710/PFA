"""Wait Auditing online orders come off the suggestions they repeat."""

from pfa_tools.tools.restock import pending
from pfa_tools.tools.restock.models import Decision


def dec(sku, pid, action, wh, qty, cases, pool=None):
    return Decision(sku=sku, product_id=pid, action=action, from_warehouse=wh, quantity=qty,
                    quantity_cases=cases, source_pool=pool)


def raw(*orders):
    return {"pulled_at": "2026-10-09T08:00:00-07:00", "orders": list(orders)}


def order(number, trade, warehouse, *lines, to=None, expected=False):
    return {"number": number, "tradeType": trade, "tradeTypeName": str(trade), "warehouseName": warehouse,
            "transferToWarehouseName": to,
            "subs": [{"productId": pid, "number": item, "quantityTotal": qty, "isExpectedLock": expected}
                     for pid, item, qty in lines]}


WHOLESALE = {"r1": "w1", "r2": "w2", "f1": "wf", "f2": "wf"}


def test_a_transfer_order_takes_the_whole_suggestion_off():
    d = [dec("24052", "r1", "REPLENISH_RETAIL", "NJ(Ethel)", 720, 30)]
    a = pending.apply(d, raw(order("90001", pending.TRADE_TRANSFER, "Ethel", ("w1", "24052", 720))), WHOLESALE)
    assert a.decisions == [] and a.dropped == 1
    assert a.lines[0].deducted == 720 and a.lines[0].matched == ["24052"]


def test_part_is_taken_off_and_rounded_up_to_whole_cases():
    d = [dec("24052", "r1", "LOCK_STOCK", "CA", 2400, 100, "on-hand")]
    a = pending.apply(d, raw(order("90002", pending.TRADE_LOCK_STOCK, "Vernon 2640", ("w1", "24052", 1210))), WHOLESALE)
    left = a.decisions[0]
    assert (left.quantity, left.quantity_cases) == (1200, 50)  # 1,190 left → 50 cases
    assert "已扣除待审核订单 #90002 1,210 件（原 2,400 件）" in left.note


def test_other_warehouse_or_operation_is_not_touched():
    d = [dec("24052", "r1", "LOCK_STOCK", "NJ(Heller)", 720, 30, "on-hand")]
    a = pending.apply(d, raw(
        order("90003", pending.TRADE_LOCK_STOCK, "Ethel", ("w1", "24052", 720)),
        order("90004", pending.TRADE_TRANSFER, "Heller", ("w1", "24052", 720)),
    ), WHOLESALE)
    assert a.decisions == d
    assert all(l.why for l in a.lines)


def test_a_booking_into_the_ecommerce_warehouse_is_a_transfer():
    """10-09: Booking 44249, Vernon 2640 → Vernon 2640(E-commerce), was the
    day's 洛杉矶锁定库存转电商仓 suggestions to the piece."""
    d = [dec("24002", "r1", "REPLENISH_RETAIL", "CA", 528, 11),
         dec("24002", "r1", "LOCK_STOCK", "CA", 528, 11, "on-hand")]
    a = pending.apply(d, raw(order("44249", pending.TRADE_BOOKING, "Vernon 2640", ("w1", "24002", 528),
                                   to="Vernon 2640(E-commerce)")), WHOLESALE)
    assert [x.action for x in a.decisions] == ["LOCK_STOCK"]


def test_a_booking_without_a_destination_is_not_guessed():
    d = [dec("24002", "r1", "REPLENISH_RETAIL", "CA", 528, 11)]
    a = pending.apply(d, raw(order("44250", pending.TRADE_BOOKING, "Vernon 2640", ("w1", "24002", 528))), WHOLESALE)
    assert a.decisions == d


def test_a_lock_on_expected_stock_takes_expected_locks_first():
    d = [dec("24052", "r1", "LOCK_STOCK", "NJ(Ethel)", 480, 20, "on-hand"),
         dec("24052", "r1", "LOCK_STOCK", "NJ(Ethel)", 480, 20, "expected")]
    a = pending.apply(d, raw(order("90005", pending.TRADE_LOCK_STOCK, "Ethel", ("w1", "24052", 480), expected=True)), WHOLESALE)
    assert [x.source_pool for x in a.decisions] == ["on-hand"]


def test_a_flavour_family_matches_on_its_shared_wholesale_product():
    d = [dec("60396（4 口味，按 B 计）", "f2", "REPLENISH_RETAIL", "CA", 960, 10)]
    a = pending.apply(d, raw(order("90006", pending.TRADE_TRANSFER, "Vernon 2640", ("wf", "60396", 480))), WHOLESALE)
    assert (a.decisions[0].quantity, a.decisions[0].quantity_cases) == (480, 5)


def test_order_types_that_are_not_restock_are_listed_not_used():
    d = [dec("24052", "r1", "REPLENISH_RETAIL", "NJ(Ethel)", 720, 30)]
    a = pending.apply(d, raw(order("90007", 0, "Ethel", ("w1", "24052", 720))), WHOLESALE)
    assert a.decisions == d and "不对应补货操作" in a.lines[0].why


def test_no_pending_file_changes_nothing():
    d = [dec("24052", "r1", "REPLENISH_RETAIL", "NJ(Ethel)", 720, 30)]
    assert pending.apply(d, None, WHOLESALE).decisions == d
