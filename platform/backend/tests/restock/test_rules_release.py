"""Playbook rule 3 — releasing locked stock back to wholesale.

100/day split NJ 70 / CA 30, so NJ demand is 70/day and CA 30/day; 24 a case.
"""

import pytest

from pfa_tools.tools.restock.models import ProductRow, Velocity, WarehouseStock
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.release import (
    HINT_DELISTED,
    HINT_PRODUCTION,
    ReleaseRule,
    release_hints,
)

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]
ALIASES = {"ethel": "NJ(Ethel)", "heller": "NJ(Heller)", "ca": "CA"}


def make_product(sku="TEST-1", status=None, demand=None, avg_daily=100.0, avg_30d=0.0, recent=0.0, **per_warehouse):
    warehouses = {
        name: WarehouseStock(warehouse_id=f"id-{name}", warehouse_name=name)
        for name in WAREHOUSES
    }
    for alias, buckets in per_warehouse.items():
        for field, qty in buckets.items():
            setattr(warehouses[ALIASES[alias]], field, float(qty))
    product = ProductRow(
        product_id="p1", sku=sku, case_pack=24.0, avg_daily_7d=avg_daily,
        sales_past_7d=avg_daily * 7, avg_daily_30d=avg_30d, warehouses=warehouses,
    )
    if status or recent:
        product.velocity = Velocity(
            status=status or "normal",
            demand_daily=avg_daily if demand is None else demand,
            recent=recent,
        )
    return product


#: Plenty of unconfirmed wholesale orders in both regions, so 2a's order
#: condition never limits a test that isn't about it.
ORDERS = {"p1|NJ": 1_000_000, "p1|CA": 1_000_000}


def evaluate(product, orders=ORDERS):
    context = RuleContext(warehouses=WAREHOUSES, uncommitted_wholesale=orders)
    return ReleaseRule().evaluate(product, context) or []


def nj(decisions):
    return [d for d in decisions if d.to_warehouse == "NJ"]


# --- 2a: wholesale out ------------------------------------------------------


def test_wholesale_out_releases_everything_above_45_days():
    """NJ: 70/day x 45 = 3,150 kept; 1,000 retail + 9,000 locked = 10,000 →
    release 6,850 → 285 cases (rounded down)."""
    product = make_product(
        heller={"retail_saleable": 1000, "wholesale_locked_local": 9000},
    )
    rows = nj(evaluate(product))
    assert sum(d.quantity_cases for d in rows) == 285
    assert all(d.priority == "P1" for d in rows)
    assert rows[0].details["required_days"] == 45


def test_no_release_while_wholesale_still_has_a_case():
    product = make_product(
        heller={"retail_saleable": 1000, "wholesale_locked_local": 9000},
        ethel={"wholesale_saleable": 24},
    )
    assert nj(evaluate(product)) == []


def test_expected_stock_counts_as_wholesale_having_stock():
    product = make_product(
        heller={"retail_saleable": 1000, "wholesale_locked_local": 9000},
        ethel={"wholesale_expected": 480},
    )
    assert nj(evaluate(product)) == []


def test_no_release_under_45_days():
    product = make_product(heller={"retail_saleable": 1000, "wholesale_locked_local": 2000})
    assert nj(evaluate(product)) == []


def test_ethel_releases_before_heller_and_local_before_transfer_before_expected():
    product = make_product(
        heller={"wholesale_locked_local": 4800},
        ethel={
            "wholesale_locked_expected": 2400,
            "wholesale_locked_transfer": 2400,
            "wholesale_locked_local": 2400,
        },
    )
    rows = nj(evaluate(product))
    assert [(d.from_warehouse, d.source_pool) for d in rows][:3] == [
        ("NJ(Ethel)", "locked-local"),
        ("NJ(Ethel)", "locked-transfer"),
        ("NJ(Ethel)", "locked-expected"),
    ]


def test_pending_locks_are_never_released():
    product = make_product(heller={"wholesale_locked_local_pending": 100_000})
    assert evaluate(product) == []


def test_wholesale_out_comes_with_a_production_hint():
    product = make_product(heller={"retail_saleable": 1000, "wholesale_locked_local": 9000})
    hints = release_hints([product], WAREHOUSES, uncommitted_wholesale=ORDERS)
    assert [(h.kind, h.region) for h in hints] == [(HINT_PRODUCTION, "NJ")]


def test_stock_r1_is_moving_into_retail_is_not_released():
    """Heller retail is short (R1 moves locked stock in), so that locked stock
    isn't there to release."""
    product = make_product(
        heller={"retail_saleable": 0, "wholesale_locked_local": 4800},
    )
    # 14 days x 70 = 980 needed → R1 moves 41 cases (984) out of the 4,800.
    # e-com 4,800 > 45 x 70 = 3,150 → release target 1,650, but only
    # 4,800 − 984 = 3,816 is releasable — the target fits.
    rows = nj(evaluate(product))
    assert sum(d.quantity for d in rows) == 1632  # 68 cases
    assert all(d.details["source_available"] == 4800 - 984 for d in rows)


# --- 2b: slowing / delisted -------------------------------------------------


def test_locks_over_180_days_release_above_120():
    """Fastest rate 20/day (the 30-day one) → NJ 14/day; 3,000 locked = 214
    days → keep 120 x 14 = 1,680, release 1,320 = 55 cases. Heller retail
    covers R1, so nothing is being moved into retail."""
    product = make_product(
        avg_daily=10, avg_30d=20,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 3000},
        ethel={"wholesale_saleable": 100_000},
    )
    rows = nj(evaluate(product))
    assert sum(d.quantity_cases for d in rows) == 55
    assert all(d.priority == "P2" for d in rows)
    assert rows[0].details["required_days"] == 120


def test_locks_under_180_days_are_left_alone():
    """2,400 / 14 = 171 days."""
    product = make_product(
        avg_daily=10, avg_30d=20,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 2400},
        ethel={"wholesale_saleable": 100_000},
    )
    assert nj(evaluate(product)) == []


def test_the_fastest_of_30d_7d_and_2d_sizes_it():
    """Picking up again: 2-day rate 40/day → NJ 28/day; 3,000 / 28 = 107 days,
    no release, though the 30-day rate alone would have released 55 cases."""
    product = make_product(
        avg_daily=10, avg_30d=20, recent=40,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 3000},
        ethel={"wholesale_saleable": 100_000},
    )
    assert nj(evaluate(product)) == []


def test_a_quiet_two_days_never_lowers_the_rate():
    product = make_product(
        avg_daily=10, avg_30d=20, recent=0,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 3000},
        ethel={"wholesale_saleable": 100_000},
    )
    assert sum(d.quantity_cases for d in nj(evaluate(product))) == 55


def test_the_7_day_rate_counts_when_it_is_the_fastest():
    """7-day 30/day > 30-day 20/day → NJ 21/day; 3,000 / 21 = 143 days."""
    product = make_product(
        avg_daily=30, avg_30d=20,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 3000},
        ethel={"wholesale_saleable": 100_000},
    )
    assert nj(evaluate(product)) == []


def test_no_sales_on_any_window_means_no_2b():
    product = make_product(
        avg_daily=0, avg_30d=0,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 100_000},
        ethel={"wholesale_saleable": 100_000},
    )
    assert evaluate(product) == []


def test_delisted_is_a_hint_not_a_release():
    product = make_product(
        status="delisted", demand=0,
        heller={"wholesale_locked_local": 3000, "wholesale_locked_expected": 600},
    )
    assert evaluate(product) == []
    hints = release_hints([product], WAREHOUSES)
    assert [(h.kind, h.region, h.locked, h.suggested_release) for h in hints] == [
        (HINT_DELISTED, "NJ", 3600, 3600)
    ]


def test_both_triggers_take_the_larger_not_the_sum():
    """Wholesale out (keep 45 days of e-com) and slowing (keep 90 days of
    locks): the larger release wins."""
    product = make_product(
        status="slowing", demand=20, avg_30d=20,
        heller={"retail_saleable": 0, "wholesale_locked_local": 9600},
    )
    rows = nj(evaluate(product))
    # 2a: 9,600 − 45 x 14 = 8,970; 2b: 9,600 − 120 x 14 = 7,920 → 2a.
    assert rows[0].details["required_days"] == 45
    assert sum(d.quantity for d in rows) == pytest.approx(8952)  # 373 cases


def test_e_commerce_only_skus_are_never_released():
    product = make_product(sku="OL88329-A", heller={"wholesale_locked_local": 100_000})
    assert evaluate(product) == []
    assert release_hints([product], WAREHOUSES) == []


def test_stock_shipped_cross_region_is_not_also_released():
    """India-made, CA out, NJ flush with wholesale empty: R4 sends CA 100
    cases first; NJ releases only above 45 days of what's left."""
    product = make_product(
        heller={"retail_saleable": 2000},
        ethel={"wholesale_locked_local": 20_000},
        ca={"retail_saleable": 300},
    )
    product.origin = "India"
    context = RuleContext(warehouses=WAREHOUSES, ranks={"p1": 1}, uncommitted_wholesale=ORDERS)
    released = sum(
        d.quantity for d in (ReleaseRule().evaluate(product, context) or [])
        if d.to_warehouse == "NJ"
    )
    # e-com 22,000 − 2,400 shipped = 19,600; keep 45 x 70 = 3,150 → 16,450
    # → 685 cases.
    assert released == 685 * 24


def test_overlocked_expected_does_not_read_as_wholesale_out():
    """60118-A at CA: 144 saleable, expected washed from -312 to 0 — wholesale
    still has six cases, so no 2a release; the over-lock is a data hint."""
    from pfa_tools.tools.restock.rules.release import HINT_DATA

    product = make_product(
        ca={"retail_saleable": 170, "wholesale_locked_local": 360,
            "wholesale_locked_expected": 552, "wholesale_saleable": 144,
            "wholesale_expected_overlocked": 312},
        ethel={"wholesale_saleable": 100_000},
    )
    assert [d for d in evaluate(product) if d.to_warehouse == "CA"] == []
    hints = [h for h in release_hints([product], WAREHOUSES) if h.kind == HINT_DATA]
    assert [(h.region, h.overlocked) for h in hints] == [("CA", 312)]


# --- 2a needs wholesale customers waiting -----------------------------------


WHOLESALE_OUT = {"retail_saleable": 1000, "wholesale_locked_local": 9000}


def test_no_waiting_wholesale_orders_means_no_release():
    product = make_product(heller=WHOLESALE_OUT)
    assert nj(evaluate(product, orders={})) == []
    assert release_hints([product], WAREHOUSES, uncommitted_wholesale={}) == []


def test_orders_not_looked_up_means_2a_is_not_checked():
    product = make_product(heller=WHOLESALE_OUT)
    assert nj(evaluate(product, orders=None)) == []


def test_release_is_capped_at_the_waiting_orders_in_whole_cases():
    """Above 45 days is 285 cases, but only 500 pcs are waiting → 21 cases
    (504), enough to fill them."""
    product = make_product(heller=WHOLESALE_OUT)
    rows = nj(evaluate(product, orders={"p1|NJ": 500}))
    assert sum(d.quantity_cases for d in rows) == 21


def test_never_past_45_days_however_many_orders_wait():
    product = make_product(heller=WHOLESALE_OUT)
    rows = nj(evaluate(product, orders={"p1|NJ": 50_000}))
    assert sum(d.quantity_cases for d in rows) == 285


def test_orders_in_the_other_region_do_not_count():
    product = make_product(heller=WHOLESALE_OUT)
    assert nj(evaluate(product, orders={"p1|CA": 5_000})) == []


def test_2b_does_not_need_waiting_orders():
    product = make_product(
        avg_daily=10, avg_30d=20,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 3000},
        ethel={"wholesale_saleable": 100_000},
    )
    assert nj(evaluate(product, orders={}))


def test_2b_releases_expected_locks_before_on_hand():
    """Overhang comes off stock that hasn't landed yet; on-hand stays for
    e-commerce. Ethel before Heller within each pool."""
    product = make_product(
        avg_daily=10, avg_30d=20,
        heller={"retail_saleable": 2000, "wholesale_locked_local": 2400,
                "wholesale_locked_expected": 1200},
        ethel={"wholesale_locked_local": 2400, "wholesale_locked_expected": 1200,
               "wholesale_saleable": 100_000},
    )
    rows = nj(evaluate(product))
    assert [(d.from_warehouse, d.source_pool) for d in rows][:3] == [
        ("NJ(Ethel)", "locked-expected"),
        ("NJ(Heller)", "locked-expected"),
        ("NJ(Ethel)", "locked-local"),
    ]


def test_a_delisted_product_is_one_hint_across_regions():
    from pfa_tools.tools.restock.report.labels import hint_region_zh, hint_text_zh

    product = make_product(
        status="delisted", demand=0,
        heller={"wholesale_locked_local": 3000},
        ca={"wholesale_locked_local": 1200},
    )
    hints = [h for h in release_hints([product], WAREHOUSES) if h.kind == HINT_DELISTED]
    assert len(hints) == 1
    h = hints[0]
    assert (h.locked, h.suggested_release) == (4200, 4200)
    assert hint_region_zh(h) == "美东、美西"
    assert hint_text_zh(h) == "疑似下架，已锁定 4,200 件（美东 3,000、美西 1,200），建议释放 4,200 件（请确认后操作）"
