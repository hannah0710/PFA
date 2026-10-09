"""Unconfirmed wholesale orders, by region, DC Temu excluded."""

from pfa_tools.tools.restock.orders import uncommitted_by_region


def order(customer_id, qty, name="Some Wholesaler"):
    return {"customerId": customer_id, "customerName": name, "quantityTotal": qty, "status": 10}


def test_orders_are_summed_by_region_and_dc_temu_is_left_out():
    raw = {
        "dc_temu_customer_id": "temu",
        "orders": {
            "p1|Ethel": [order("a", 120), order("temu", 5000, "DC Temu")],
            "p1|Heller": [order("b", 48)],
            "p1|Vernon 2640": [order("c", 24)],
        },
    }
    assert uncommitted_by_region(raw) == {"p1|NJ": 168, "p1|CA": 24}


def test_warehouses_outside_both_regions_are_ignored():
    raw = {"dc_temu_customer_id": None, "orders": {"p1|Onderdonk": [order("a", 100)]}}
    assert uncommitted_by_region(raw) == {}


def test_without_the_dc_temu_id_its_orders_are_dropped_by_name():
    raw = {
        "dc_temu_customer_id": None,
        "orders": {"p1|Ethel": [order("x", 500, "DC TEMU"), order("y", 12)]},
    }
    assert uncommitted_by_region(raw) == {"p1|NJ": 12}


def test_only_dc_temu_waiting_means_no_wholesale_demand():
    raw = {"dc_temu_customer_id": "temu", "orders": {"p1|Ethel": [order("temu", 500)]}}
    assert uncommitted_by_region(raw) == {}


# --- live and priced like wholesale -----------------------------------------

from datetime import date

from pfa_tools.tools.restock.orders import (
    COUNTED,
    COUNTED_PRICE_UNKNOWN,
    SKIP_LOW_PRICE,
    SKIP_OVERDUE,
    assess,
    line_price,
)

AS_OF = date(2026, 10, 7)


def priced_raw(expected="2026-10-01", line=None, order_discount=None, unit_price=10.0):
    details = {"order": {"subs": [line] if line else [], **(order_discount or {})}}
    return {
        "as_of": AS_OF.isoformat(),
        "dc_temu_customer_id": "temu",
        "orders": {"p1|Ethel": [{"id": "o1", "customerId": "c", "quantityTotal": 240,
                                 "expectedDate": f"{expected}T15:00:00.000+08:00"}]},
        "details": {"o1": details},
        "products": {"p1": {"wholesale_product_id": "w1", "unit_price": unit_price}},
    }


def test_an_order_more_than_14_days_late_is_dead():
    """41737: expected 2026-07-14, still Wait Auditing on 10-07."""
    totals, verdicts = assess(priced_raw(expected="2026-07-14"))
    assert totals == {} and verdicts[SKIP_OVERDUE] == 1


def test_exactly_14_days_late_still_counts():
    totals, _ = assess(priced_raw(expected="2026-09-23",
                                  line={"productId": "w1", "discountedPrice": 10}))
    assert totals == {"p1|NJ": 240}


def test_a_future_ship_date_counts():
    totals, verdicts = assess(priced_raw(expected="2026-11-01",
                                         line={"productId": "w1", "discountedPrice": 10}))
    assert totals == {"p1|NJ": 240} and verdicts[COUNTED] == 1


def test_priced_under_90_percent_of_unit_price_is_left_out():
    totals, verdicts = assess(priced_raw(line={"productId": "w1", "discountedPrice": 8.99}))
    assert totals == {} and verdicts[SKIP_LOW_PRICE] == 1


def test_exactly_90_percent_counts():
    totals, _ = assess(priced_raw(line={"productId": "w1", "discountedPrice": 9.0}))
    assert totals == {"p1|NJ": 240}


def test_a_percentage_order_discount_is_applied_before_comparing():
    """9.50 a piece, then 10% off the order = 8.55 < 9.00."""
    raw = priced_raw(line={"productId": "w1", "discountedPrice": 9.5},
                     order_discount={"discountModel": 0, "discount": 10})
    totals, verdicts = assess(raw)
    assert totals == {} and verdicts[SKIP_LOW_PRICE] == 1


def test_an_amount_order_discount_is_not_spread_over_lines():
    raw = priced_raw(line={"productId": "w1", "discountedPrice": 9.5},
                     order_discount={"discountModel": 1, "discount": 500})
    assert assess(raw)[0] == {"p1|NJ": 240}


def test_an_unreadable_price_is_counted_and_flagged():
    totals, verdicts = assess(priced_raw(line=None))
    assert totals == {"p1|NJ": 240} and verdicts[COUNTED_PRICE_UNKNOWN] == 1


def test_line_price_reads_this_products_line_only():
    details = {"order": {"subs": [{"productId": "other", "discountedPrice": 1},
                                  {"productId": "w1", "discountedPrice": 7.5}]}}
    assert line_price(details, "w1") == 7.5
