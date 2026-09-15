"""Playbook rule 2 — e-commerce lock cover.

Synthetic cases use round numbers so the arithmetic is checkable by hand; the
fixture cases pin the rule to real rows.
"""

import pytest

from restock_advisor.models import ProductRow, WarehouseStock
from restock_advisor.rank import rank_by_sales
from restock_advisor.rules.base import RuleContext
from restock_advisor.rules.lock_cover import (
    BLOCKED_NOTHING_LOCKABLE,
    COVERAGE_FIELDS,
    Arrival,
    LockCoverRule,
    LockRegion,
    arrival_lookup_candidates,
    blocked_summary,
    parse_arrival,
)
from restock_advisor.wash import warehouse_names, wash_rows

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
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(10, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    assert nj[0].source_pool == "expected"
    assert nj[0].from_warehouse == "NJ(Heller)"


def test_expected_stock_is_ignored_when_it_lands_too_late():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(40, 5_000)]}  # cover is ~17 days
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "on-hand"


def test_only_shipments_inside_the_window_are_counted():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [arriving(10, 480), arriving(40, 50_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"]
    expected_row = [d for d in nj if d.source_pool == "expected"][0]
    assert expected_row.details["source_available"] == 480


def test_a_shipment_arriving_exactly_on_the_boundary_qualifies():
    product = make_product(
        heller={"retail_saleable": 1400, "wholesale_saleable": 100_000},
    )
    cover_days = 1400 / 70  # 20.0
    arrivals = {"p1|NJ(Heller)": [arriving(cover_days, 5_000)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "expected"


def test_expected_stock_tops_up_from_on_hand_when_short():
    """The preferred pool doesn't have to cover the whole gap."""
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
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
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
    )
    arrivals = {"p1|NJ(Heller)": [Arrival(quantity=5_000, days_until_delivery=None)]}
    nj = [d for d in evaluate(product, arrivals) if d.to_warehouse == "NJ"][0]
    assert nj.source_pool == "expected"
    assert nj.needs_review
    assert "ETA unknown" in nj.reason


def test_dated_shipments_do_not_inherit_the_review_flag():
    product = make_product(
        heller={"retail_saleable": 1200, "wholesale_saleable": 100_000},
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


def test_blocked_summary_separates_the_reasons(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    summary = blocked_summary(products, warehouse_names(products))
    assert set(summary) <= {BLOCKED_NOTHING_LOCKABLE}
