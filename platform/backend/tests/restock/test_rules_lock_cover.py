"""Playbook rule 2 — e-commerce lock cover.

Synthetic cases use round numbers so the arithmetic is checkable by hand; the
fixture cases pin the rule to real rows.
"""

import pytest

from pfa_tools.tools.restock.models import ProductRow, WarehouseStock
from pfa_tools.tools.restock.rank import rank_by_sales
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.lock_cover import (
    BLOCKED_NOTHING_LOCKABLE,
    COVERAGE_FIELDS,
    Arrival,
    LockCoverRule,
    LockRegion,
    arrival_lookup_candidates,
    blocked_summary,
    listing_alerts,
    parse_arrival,
)
from pfa_tools.tools.restock.wash import warehouse_names, wash_rows

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]
ALIASES = {"ethel": "NJ(Ethel)", "heller": "NJ(Heller)", "ca": "CA", "cad": "CAD"}


def make_product(avg_daily=100.0, case_pack=24.0, **per_warehouse) -> ProductRow:
    """A product selling `avg_daily` a day.

    Each keyword is a warehouse alias mapping to a dict of stock fields, so a
    test says exactly which pool it is exercising.
    """
    warehouses = {
        name: WarehouseStock(warehouse_id=f"id-{name}", warehouse_name=name)
        for name in WAREHOUSES
    }
    for alias, buckets in per_warehouse.items():
        stock = warehouses[ALIASES[alias]]
        for field, qty in buckets.items():
            setattr(stock, field, float(qty))
    return ProductRow(
        product_id="p1",
        sku="TEST-1",
        case_pack=case_pack,
        avg_daily_7d=avg_daily,
        sales_past_7d=avg_daily * 7,
        warehouses=warehouses,
    )


def context(arrivals=None, warehouses=WAREHOUSES) -> RuleContext:
    return RuleContext(warehouses=list(warehouses), expected_arrivals=arrivals or {})


def evaluate(product, arrivals=None, warehouses=WAREHOUSES):
    return LockCoverRule().evaluate(product, context(arrivals, warehouses)) or []


def arriving(days, quantity, **kw):
    return Arrival(quantity=quantity, days_until_delivery=days, **kw)


# --- coverage and the requirement ------------------------------------------


def test_requirement_is_sixty_days_of_the_regions_share():
    """100/day → NJ needs 60 × 70% × 100 = 4,200."""
    decisions = evaluate(
        make_product(heller={"retail_saleable": 1200, "wholesale_saleable": 100_000})
    )
    nj = [d for d in decisions if d.to_warehouse == "NJ"][0]
    assert nj.details["required"] == 4200
    assert nj.details["shortfall"] == 3000
    assert nj.details["cover_days"] == pytest.approx(1200 / 70, abs=0.01)


def test_coverage_sums_every_committed_pool():
    """Retail on hand and inbound, plus all six lock buckets — 100 pcs each."""
    buckets = {field: 100 for field in COVERAGE_FIELDS}
    buckets["wholesale_saleable"] = 100_000
    nj = [d for d in evaluate(make_product(heller=buckets)) if d.to_warehouse == "NJ"][0]
    assert nj.details["available"] == 100 * len(COVERAGE_FIELDS)


def test_pending_locks_count_as_coverage_here():
    """Rule 1 refuses to move a pending lock; rule 2 still counts the stock as
    spoken for."""
    without = make_product(heller={"retail_saleable": 1200, "wholesale_saleable": 100_000})
    with_pending = make_product(
        heller={
            "retail_saleable": 1200,
            "wholesale_locked_local_pending": 600,
            "wholesale_saleable": 100_000,
        }
    )
    gap_without = [d for d in evaluate(without) if d.to_warehouse == "NJ"][0]
    gap_with = [d for d in evaluate(with_pending) if d.to_warehouse == "NJ"][0]
    assert gap_without.details["shortfall"] - gap_with.details["shortfall"] == 600


def test_nj_pools_both_warehouses_but_ca_stands_alone():
    product = make_product(
        heller={"retail_saleable": 2000},
        ethel={"retail_saleable": 2200, "wholesale_saleable": 100_000},
        ca={"retail_saleable": 100_000},
    )
    # NJ coverage is 4,200 — exactly the requirement, so no NJ row.
    assert [d for d in evaluate(product) if d.to_warehouse == "NJ"] == []


def test_no_decision_when_nothing_sold():
    assert evaluate(make_product(avg_daily=0)) == []


# --- where the lock is placed ----------------------------------------------


def test_heller_is_locked_before_ethel():
    product = make_product(
        heller={"wholesale_saleable": 240},
        ethel={"wholesale_saleable": 100_000},
    )
    nj = [d for d in evaluate(product) if d.to_warehouse == "NJ"]
    assert [(d.from_warehouse, d.quantity_cases) for d in nj][:2] == [
        ("NJ(Heller)", 10),
        ("NJ(Ethel)", 165),
    ]


def test_on_hand_is_used_when_no_arrival_data_exists():
    product = make_product(
        heller={"wholesale_saleable": 100_000, "wholesale_expected": 50_000}
    )
    nj = [d for d in evaluate(product) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "on-hand"


def test_expected_stock_wins_when_it_lands_inside_the_cover():
    """Coverage of 1,200 lasts ~17 days; a shipment 10 days out carries the lock
    and leaves the saleable stock for the wholesale team."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(10, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert nj[0].source_pool == "expected"
    assert nj[0].from_warehouse == "NJ(Heller)"


def test_late_expected_stock_waits_behind_on_hand():
    """Cover is ~17 days; a shipment 40 days out doesn't jump the queue when
    on-hand stock can cover the gap."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(40, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert [d.source_pool for d in nj] == ["on-hand"]
    assert not nj[0].listing_risk


def test_late_expected_stock_is_locked_when_on_hand_runs_out():
    """Gap 3,000 = 125 cases; on-hand covers 20, the late shipment the rest —
    flagged so the live-stream listing gets adjusted through the stockout."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 480, "wholesale_expected": 5_000},
    )
    arrivals = {
        "p1|NJ(Heller)": [arriving(40, 5_000, delivery_date="2026-11-15")]
    }
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert [(d.source_pool, d.quantity_cases) for d in nj] == [
        ("on-hand", 20),
        ("expected-late", 105),
    ]
    on_hand, late = nj
    assert not on_hand.listing_risk
    assert late.listing_risk
    assert late.arrival_date == "2026-11-15"
    assert late.details["arrival_days"] == 40
    # Cover is 1,200 / 70 ≈ 17.1 days, so ~22.9 days with nothing to sell.
    assert late.details["stockout_gap_days"] == pytest.approx(40 - 1200 / 70, abs=0.1)
    assert "live-stream listing" in late.reason
    assert not late.needs_review


# --- already-locked expected stock ------------------------------------------


def test_only_the_unlocked_part_of_a_shipment_is_lockable():
    """A 1,200 shipment with 720 already locked leaves 480 = 20 cases."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 480},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(5, 1_200, quantity_locked=720)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert [(d.source_pool, d.quantity_cases) for d in nj] == [
        ("expected", 20),
        ("on-hand", 105),
    ]
    assert nj[0].details["source_available"] == 480


def test_a_fully_locked_shipment_contributes_nothing():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 0},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(5, 1_200, quantity_locked=1_200)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert {d.source_pool for d in nj} == {"on-hand"}


def test_expected_is_capped_at_the_reports_unlocked_figure():
    """Shipment rows can disagree with the report; the report's unlocked
    expected wins, and the cap trims the latest shipment first."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 0, "wholesale_expected": 720},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(40, 5_000), arriving(5, 480)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert [(d.source_pool, d.quantity) for d in nj] == [
        ("expected", 480),
        ("expected-late", 240),
    ]


def test_only_shipments_inside_the_window_are_counted():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(10, 480), arriving(40, 50_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    expected_row = [d for d in nj if d.source_pool == "expected"][0]
    assert expected_row.details["source_available"] == 480


def test_a_shipment_arriving_exactly_on_the_boundary_qualifies():
    product = make_product(
        heller={"retail_saleable": 1400, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    cover_days = 1400 / 70  # 20.0
    arrivals = {"p1|NJ(Heller)": [arriving(cover_days, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "expected"


def test_expected_stock_tops_up_from_on_hand_when_short():
    """The preferred pool doesn't have to cover the whole gap."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(5, 480)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert [(d.source_pool, d.quantity_cases) for d in nj] == [
        ("expected", 20),
        ("on-hand", 105),
    ]
    assert sum(d.quantity for d in nj) == 3000


# --- shipments with no usable date -----------------------------------------


def test_an_undated_shipment_is_recommended_but_flagged():
    """Rare — 1 of 95 shipments on the last real pull — so it's surfaced for a
    person rather than silently trusted or silently dropped."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [Arrival(quantity=5_000, days_until_delivery=None)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "expected"
    assert nj.needs_review
    assert "ETA unknown" in nj.reason


def test_dated_shipments_do_not_inherit_the_review_flag():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(5, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert not nj.needs_review


# --- no minimum-size floor --------------------------------------------------
#
# An earlier version dropped a lock/transfer under 10 cases as "not worth the
# labor" — removed (see rules/retail_cover.py's module docstring): any amount
# that rounds up to at least one whole case is raised, down to a single case.


def test_a_small_gap_still_produces_a_decision():
    """9 cases still gets a decision — there is nothing below it to clear."""
    product = make_product(
        heller={"retail_saleable": 4000, "wholesale_saleable": 100_000},
        ca={"retail_saleable": 100_000},
    )
    assert LockCoverRule().assess(product, context())[0].need_cases == 9
    nj = [d for d in evaluate(product) if d.to_warehouse == "NJ"][0]
    assert nj.quantity_cases == 9


def test_a_single_case_gap_still_produces_a_decision():
    product = make_product(
        heller={"retail_saleable": 4176, "wholesale_saleable": 100_000},
        ca={"retail_saleable": 100_000},
    )
    assert LockCoverRule().assess(product, context())[0].need_cases == 1
    nj = [d for d in evaluate(product) if d.to_warehouse == "NJ"][0]
    assert nj.quantity_cases == 1


def test_a_regional_need_can_split_across_warehouses_even_when_small():
    """3 cases at Heller plus 3 at Ethel — each leg on its own would still be
    kept, since there is no floor either leg needs to clear together."""
    product = make_product(
        heller={"retail_saleable": 4056, "wholesale_saleable": 72},
        ethel={"wholesale_saleable": 72},
        ca={"retail_saleable": 100_000},
    )
    nj = [d for d in evaluate(product) if d.to_warehouse == "NJ"]
    assert [(d.from_warehouse, d.quantity_cases) for d in nj] == [
        ("NJ(Heller)", 3),
        ("NJ(Ethel)", 3),
    ]


def test_nothing_lockable_versus_something_lockable_but_sub_case():
    """Zero unlocked stock is blocked; a little unlocked stock that still
    rounds up to at least one case is not — there is nothing between those
    two states any more."""
    nothing = make_product(heller={"retail_saleable": 1200}, ca={"retail_saleable": 100_000})
    assert LockCoverRule().assess(nothing, context())[0].blocked_reason == (
        BLOCKED_NOTHING_LOCKABLE
    )

    small = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 120},
        ca={"retail_saleable": 100_000},
    )
    small_assessment = LockCoverRule().assess(small, context())[0]
    assert small_assessment.blocked_reason is None
    assert small_assessment.viable


# --- configuration and parsing ---------------------------------------------


def test_demand_shares_must_sum_to_one():
    with pytest.raises(ValueError, match="sum to 1.0"):
        LockCoverRule(regions=[LockRegion("NJ", 0.7, ("NJ(Heller)",))])


def test_parse_arrival_derives_days_from_the_delivery_date():
    """`expectedDays` is transit duration, not time until arrival, so it is not
    used: this shipment departed long ago and lands in 2 days."""
    from datetime import date

    arrival = parse_arrival(
        {
            "quantityExpected": 3072,
            "quantityLock": 1000,
            "expectedDays": 53,
            "departureDate": "2026-08-24T00:00:00.000+08:00",
            "deliveryDate": "2026-10-16T00:00:00.000+08:00",
            "transportOrderNumber": "CQ20260807037007",
            "transportOrderStatusName": "In Transit",
        },
        today=date(2026, 10, 14),
    )
    assert arrival.quantity == 3072
    assert arrival.days_until_delivery == 2
    assert arrival.delivery_date == "2026-10-16"
    assert arrival.transport_order == "CQ20260807037007"


def test_parse_arrival_treats_an_overdue_shipment_as_arriving_now():
    from datetime import date

    arrival = parse_arrival(
        {"quantityExpected": 100, "deliveryDate": "2026-09-01T00:00:00.000+08:00"},
        today=date(2026, 10, 14),
    )
    assert arrival.days_until_delivery == 0


def test_parse_arrival_keeps_the_locked_part_separate():
    arrival = parse_arrival({"quantityExpected": 3072, "quantityLock": 1000})
    assert arrival.quantity == 3072
    assert arrival.quantity_locked == 1000
    assert arrival.unlocked == 2072


def test_an_over_locked_shipment_reads_as_nothing_left():
    """Seen live: 87118-A at Ethel, 24,072 locked against 23,016 expected."""
    assert parse_arrival({"quantityExpected": 100, "quantityLock": 150}).unlocked == 0


def test_parse_arrival_ignores_total_qty():
    """`totalQty` reads 0 on every row despite the portal's grid using it."""
    arrival = parse_arrival({"quantityExpected": 480, "totalQty": 0})
    assert arrival.quantity == 480
    assert arrival.days_until_delivery is None


# --- against real rows ------------------------------------------------------


def test_real_rows_without_arrivals_lock_on_hand_stock(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    warehouses = warehouse_names(products)
    rule = LockCoverRule()
    ctx = RuleContext(warehouses=warehouses)

    produced = [d for p in products for d in (rule.evaluate(p, ctx) or [])]
    assert produced
    assert {d.source_pool for d in produced} == {"on-hand"}
    assert all(d.action == "LOCK_STOCK" for d in produced)
    assert all(d.quantity % p.case_pack == 0
               for d in produced
               for p in products if p.product_id == d.product_id)
    assert all(d.quantity <= d.details["source_available"] for d in produced)


def test_arrival_candidates_are_limited_to_products_that_need_lock(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    warehouses = warehouse_names(products)
    candidates = arrival_lookup_candidates(products, warehouses)

    by_id = {p.product_id: p for p in products}
    for product_id, warehouse in candidates:
        assert by_id[product_id].warehouses[warehouse].wholesale_expected > 0
    assert len(candidates) < len(products) * len(warehouses)


def test_listing_alerts_roll_up_late_locks_per_region():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_expected": 480},
        ethel={"wholesale_expected": 5_000},
    )
    arrivals = {
        "p1|NJ(Heller)": [arriving(30, 480, delivery_date="2026-11-05")],
        "p1|NJ(Ethel)": [arriving(40, 5_000, delivery_date="2026-11-15")],
    }
    decisions = evaluate(product, arrivals)
    for d in decisions:
        d.sales_rank = 3
    alerts = listing_alerts(decisions)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.region == "NJ"
    assert alert.warehouses == ("NJ(Heller)", "NJ(Ethel)")
    # The earliest late arrival ends the stockout, so it sets the dates.
    assert alert.arrival_date == "2026-11-05"
    assert alert.stockout_gap_days == pytest.approx(30 - 1200 / 70, abs=0.1)
    assert alert.stockout_date == "2026-10-23"  # 11-05 minus ~13 days
    assert alert.cases == 125
    assert alert.sales_rank == 3


def test_listing_alerts_ignore_decisions_without_late_stock():
    product = make_product(heller={"retail_saleable": 1200, "wholesale_saleable": 100_000})
    assert listing_alerts(evaluate(product)) == []


def test_blocked_summary_separates_the_reasons(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    summary = blocked_summary(products, warehouse_names(products))
    assert set(summary) <= {BLOCKED_NOTHING_LOCKABLE}


# --- shipments that can't be locked -----------------------------------------

from pfa_tools.tools.restock.rules.lock_cover import is_unreliable, mark_unreliable


def test_a_receiving_shipment_is_not_lockable():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 5_000},
    )
    arrivals = mark_unreliable({"p1|NJ(Heller)": [arriving(5, 5_000, status_code=25)]})
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert {d.source_pool for d in nj} == {"on-hand"}


def test_overdue_more_than_15_days_is_unreliable_15_is_not():
    """39006: due 2026-02-19, still expected on 10-08 — 231 days over."""
    assert is_unreliable(arriving(0, 100, days_overdue=16))
    assert not is_unreliable(arriving(0, 100, days_overdue=15))
    assert not is_unreliable(arriving(0, 100, days_overdue=15, status_code=20))
    assert is_unreliable(arriving(0, 100, days_overdue=3), max_overdue_days=2)


def test_a_slightly_overdue_shipment_still_counts_as_arriving_now():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000, "wholesale_expected": 5_000},
    )
    arrivals = mark_unreliable({"p1|NJ(Heller)": [arriving(0, 5_000, days_overdue=10)]})
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert nj[0].source_pool == "expected"


def test_parse_arrival_reads_status_and_days_overdue():
    from datetime import date

    a = parse_arrival(
        {"quantityExpected": 240, "deliveryDate": "2026-02-19T00:00:00.000+08:00",
         "transportOrderStatus": 25, "transportOrderStatusName": "Receiveing"},
        today=date(2026, 10, 8),
    )
    assert (a.status_code, a.days_overdue, a.days_until_delivery) == (25, 231, 0)


# --- too slow in a region to lock for -------------------------------------------


def test_a_region_selling_under_one_a_day_gets_no_lock():
    """3/day nationally: NJ's 70% is 2.1/day (locks), CA's 30% is 0.9/day (no lock)."""
    product = make_product(avg_daily=3.0, case_pack=1.0, ethel={"wholesale_saleable": 1000}, ca={"wholesale_saleable": 1000})
    rule = LockCoverRule(min_region_daily=1.0)
    regions = {d.to_warehouse or d.from_warehouse for d in rule.evaluate(product, context()) or []}
    assert "CA" not in regions and regions
    assert {a.region for a in rule.assess(product, context())} == {"NJ"}


def test_a_bundle_is_judged_in_bundles_sold():
    from pfa_tools.tools.restock.units import region_daily_7d

    product = make_product(avg_daily=4.0)
    product.sku = "60393-4-COLOR_MIXING"
    product.sales_past_7d = 4 * 7 * 4  # rules see singles: 4 bundles/day × 4
    assert region_daily_7d(product, 0.3) == 1.2


# --- bridging the wait for expected locks -----------------------------------


def _lock(decisions, region):
    return [(d.from_warehouse, d.source_pool, d.quantity_cases) for d in decisions if d.to_warehouse == region]


def test_expected_locks_alone_do_not_leave_the_shelf_empty():
    """60113-A at CA, 2026-12-22: 91 days covered on paper, all of it at sea."""
    product = make_product(
        avg_daily=468 / 7,
        ca={"wholesale_locked_expected": 1824, "wholesale_saleable": 888, "wholesale_expected": 576},
        ethel={"wholesale_locked_local": 4200},
    )
    [d] = evaluate(product)
    # 10 days × 20.06/day = 200.6 → 9 cases, from the building, not from expected.
    assert (d.from_warehouse, d.source_pool, d.quantity, d.quantity_cases) == ("CA", "on-hand", 216, 9)
    assert (d.details["cover_days"], d.details["required_days"]) == (0, 10)
    assert "锁好后调到电商仓" in d.reason


def test_usable_stock_that_lasts_needs_no_bridge():
    stock = {"wholesale_locked_expected": 2400, "wholesale_saleable": 10_000}
    # CA sells 30/day: 300 usable is exactly 10 days.
    assert not _lock(evaluate(make_product(ca={**stock, "retail_saleable": 300})), "CA")
    assert not _lock(evaluate(make_product(ca={**stock, "wholesale_locked_local": 200, "transfer_wait_receive": 100})), "CA")
    assert _lock(evaluate(make_product(ca={**stock, "retail_saleable": 276})), "CA") == [("CA", "on-hand", 1)]


def test_no_bridge_without_saleable_stock_and_none_reported_as_blocked():
    product = make_product(ca={"wholesale_locked_expected": 2400, "wholesale_saleable": 23})
    assert not [a for a in LockCoverRule().assess(product, context()) if a.region == "CA"]


def test_the_bridge_counts_toward_the_two_month_gap():
    """CA needs 1,800 for 60 days and holds 1,200, all expected: 25 cases short.
    300 of it (13 cases) is needed now, from the building; the rest can wait."""
    product = make_product(
        ca={"wholesale_locked_expected": 1200, "wholesale_saleable": 312, "wholesale_expected": 5000}
    )
    produced = evaluate(product, {"p1|CA": [arriving(20, 5000)]})
    assert _lock(produced, "CA") == [("CA", "expected", 12), ("CA", "on-hand", 13)]


def test_a_bridge_larger_than_the_two_month_gap_is_locked_in_full():
    product = make_product(ca={"wholesale_locked_expected": 1776, "wholesale_saleable": 5000})
    assert _lock(evaluate(product), "CA") == [("CA", "on-hand", 13)]


def test_nj_bridges_from_heller_before_ethel():
    # 70/day × 14 = 980 → 41 cases.
    product = make_product(
        heller={"wholesale_locked_expected": 5000, "wholesale_saleable": 240},
        ethel={"wholesale_saleable": 5000},
    )
    assert _lock(evaluate(product), "NJ") == [("NJ(Heller)", "on-hand", 10), ("NJ(Ethel)", "on-hand", 31)]
