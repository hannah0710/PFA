"""Current selling rate — when the 7-day average stops being the right one.

Each synthetic store pairs the product under test with a steady "anchor"
product, so the store-wide rhythm factor is something the test controls rather
than an accident of the one product in it.
"""

import pytest

from pfa_tools.tools.restock import velocity
from pfa_tools.tools.restock.models import ProductRow
from pfa_tools.tools.restock.rank import rank_by_sales
from pfa_tools.tools.restock.wash import exclude_jewelry, wash_rows


def product(sku, avg7, s1, s2, case_pack=24.0, s7=None) -> ProductRow:
    return ProductRow(
        product_id=sku,
        sku=sku,
        case_pack=case_pack,
        avg_daily_7d=avg7,
        sales_past_7d=avg7 * 7 if s7 is None else s7,
        sales_past_1d=s1,
        sales_past_2d=s2,
    )


def steady(avg7=100.0) -> ProductRow:
    """Sells exactly its 7-day average every day — keeps the store factor at 1."""
    return product("ANCHOR", avg7, avg7, avg7 * 2)


def status_of(target, *others):
    velocity.apply([target, *others])
    return target.velocity


# --- was the latest day recorded? -------------------------------------------


def test_every_product_equal_means_the_latest_day_is_missing():
    store = [product("A", 100, 200, 200), product("B", 50, 90, 90)]
    assert not velocity.day_mode(store).latest_recorded


def test_every_latest_day_zero_means_it_is_missing():
    """Seen on 2026-09-20: s1 read 0 on every row."""
    store = [product("A", 100, 0, 150), product("B", 50, 0, 80)]
    assert not velocity.day_mode(store).latest_recorded


def test_a_product_with_no_sales_does_not_hide_a_recorded_day():
    """s2 = 0 implies s1 = 0 — it agrees with either test and changes neither.
    It still gets assessed (it may be the delisted one)."""
    store = [product("A", 100, 100, 200), product("B", 50, 0, 0)]
    assert velocity.day_mode(store).latest_recorded


def test_mixed_figures_mean_the_latest_day_is_recorded():
    store = [product("A", 100, 100, 200), product("B", 50, 50, 50)]
    assert velocity.day_mode(store).latest_recorded


def test_unrecorded_day_reads_last_two_days_as_the_latest_day():
    target = product("T", 100, 300, 300)
    v = status_of(target, product("A", 100, 300, 300))
    assert v.last_day == 300
    assert v.recent == 300


def test_recorded_day_reads_two_days_as_a_cumulative_total():
    v = status_of(product("T", 100, 120, 200), steady())
    assert v.last_day == 120
    assert v.recent == 100


# --- store-wide rhythm ------------------------------------------------------


def test_a_store_wide_lift_is_not_a_surge():
    """Every product running 1.8x its average is the week's rhythm, not 200
    new launches."""
    store = [product(f"P{i}", 100, 180, 360) for i in range(5)]
    velocity.apply(store)
    assert {p.velocity.status for p in store} == {velocity.NORMAL}
    assert store[0].velocity.recent_norm == pytest.approx(100)


def test_rhythm_factor_is_the_store_ratio():
    store = [product("A", 100, 180, 360), product("B", 100, 180, 360)]
    mode = velocity.day_mode(store)
    assert mode.recent_factor == pytest.approx(1.8)
    assert mode.last_day_factor == pytest.approx(1.8)


# --- statuses ---------------------------------------------------------------


def test_steady_seller_is_normal_on_its_7_day_average():
    v = status_of(product("T", 100, 100, 200), steady())
    assert (v.status, v.basis, v.demand_daily) == ("normal", "avg7", 100)


def test_two_quiet_days_mean_delisted_with_no_demand():
    v = status_of(product("T", 100, 0, 5), steady(), steady())
    assert v.status == velocity.DELISTED
    assert v.demand_daily == 0


def test_one_quiet_day_after_a_normal_one_is_not_delisted():
    """Skipped on today's stream, sold yesterday — slowing at most."""
    v = status_of(product("T", 100, 0, 100), steady(), steady())
    assert v.status != velocity.DELISTED


def test_on_an_unrecorded_day_one_quiet_day_is_enough():
    """Only one real day to go on."""
    store = [product("T", 100, 0, 0), product("A", 100, 150, 150), product("B", 100, 150, 150)]
    velocity.apply(store)
    assert store[0].velocity.status == velocity.DELISTED


def test_a_halved_rate_is_slowing_and_demand_follows_it():
    v = status_of(product("T", 100, 40, 80), steady(), steady(), steady())
    assert v.status == velocity.SLOWING
    assert v.basis == "recent"
    assert v.demand_daily == pytest.approx(v.recent_norm)
    assert v.demand_daily < 100


def test_a_doubled_rate_is_surging_on_the_latest_day():
    v = status_of(product("T", 100, 300, 500), *[steady() for _ in range(10)])
    assert v.status == velocity.SURGING
    assert v.basis == "last_day"
    assert v.demand_daily == pytest.approx(v.last_day_norm)
    assert v.demand_daily > 200


def test_a_surge_never_sizes_demand_below_the_7_day_average():
    """Big day before, quiet latest day: still surging on the 2-day rate, but
    demand doesn't drop under the usual."""
    v = status_of(product("T", 100, 50, 450), *[steady() for _ in range(10)])
    assert v.status == velocity.SURGING
    assert v.demand_daily == 100


def test_one_lumpy_case_a_week_is_never_reclassified():
    """50000-A: one case all week, landing in the last two days — not a surge,
    and two quiet days after it aren't a delisting either."""
    landed = status_of(product("T", 24 / 7, 0, 24, case_pack=24, s7=24), steady())
    assert landed.status == velocity.NORMAL
    gone = status_of(product("T", 24 / 7, 0, 0, case_pack=24, s7=24), steady())
    assert gone.status == velocity.NORMAL
    assert gone.demand_daily == pytest.approx(24 / 7)


def test_four_cases_a_week_is_still_under_the_bar():
    v = status_of(product("T", 96 / 7, 0, 0, case_pack=24, s7=96), steady())
    assert v.status == velocity.NORMAL


def test_five_cases_a_week_is_classified():
    v = status_of(product("T", 120 / 7, 0, 0, case_pack=24, s7=120), steady())
    assert v.status == velocity.DELISTED


def test_rules_read_demand_daily_not_the_raw_average():
    p = product("T", 100, 0, 0)
    assert p.demand_daily == 100  # not assessed yet: falls back to avg7
    velocity.apply([p, steady(), steady()])
    assert p.demand_daily == 0


# --- against real rows ------------------------------------------------------


def test_real_pull_classifies_a_minority(raw_rows):
    products, _ = exclude_jewelry(wash_rows(raw_rows))
    velocity.apply(products)
    flagged = [p for p in products if p.velocity.status != velocity.NORMAL]
    assert len(flagged) < len(products) / 2


def test_jewelry_is_excluded_before_anything_else(raw_rows):
    products, dropped = exclude_jewelry(rank_by_sales(wash_rows(raw_rows)))
    assert all(p.category != "Jewelry" for p in products)
    assert dropped == sum(1 for p in wash_rows(raw_rows) if p.category == "Jewelry")


# --- unrefreshed sales -------------------------------------------------------


def _row(sku, s1, s2, s7, s30):
    return {"productNumber": sku, "quantitySalePast1": s1, "quantitySalePast2": s2,
            "quantitySalePast7": s7, "quantitySalePast30": s30}


def test_identical_sales_read_as_stale():
    before = [_row(f"P{i}", 10, 20, 70, 300) for i in range(10)]
    same, compared = velocity.stale_sales(before, before)
    assert (same, compared) == (10, 10)
    assert velocity.looks_stale(same, compared)


def test_a_refreshed_report_is_not_stale():
    before = [_row(f"P{i}", 10, 20, 70, 300) for i in range(10)]
    after = [_row(f"P{i}", 12, 22, 72, 302) for i in range(8)] + before[8:]
    same, compared = velocity.stale_sales(after, before)
    assert (same, compared) == (2, 10)
    assert not velocity.looks_stale(same, compared)


def test_products_with_no_sales_either_time_are_not_counted():
    before = [_row("A", 0, 0, 0, 0), _row("B", 1, 2, 7, 30)]
    assert velocity.stale_sales(before, before) == (1, 1)


def test_new_products_are_not_compared():
    assert velocity.stale_sales([_row("NEW", 1, 2, 7, 30)], []) == (0, 0)
