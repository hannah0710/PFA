"""Playbook rule 1 — retail cover shortfall.

The synthetic cases use round numbers so the arithmetic can be checked by hand;
the fixture cases pin the rule to real rows from a live pull.
"""

import pytest

from pfa_tools.tools.restock.models import ProductRow, WarehouseStock
from pfa_tools.tools.restock.rank import rank_by_sales
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.engine import build_context
from pfa_tools.tools.restock.rules.retail_cover import (
    BLOCKED_NO_LOCK,
    CoverTarget,
    RetailCoverRule,
    blocked_summary,
)
from pfa_tools.tools.restock.wash import warehouse_names, wash_rows

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]


def make_product(
    avg_daily=100.0,
    case_pack=24.0,
    locked=1_000_000.0,
    ethel_locked=0.0,
    **stock_by_warehouse,
) -> ProductRow:
    """A product selling `avg_daily` a day, with named per-warehouse retail stock.

    Each keyword is a warehouse alias mapping to on-hand pieces, or to a dict of
    the individual stock buckets.

    `locked` seeds the destination warehouses' wholesale locked-local pools —
    the supply a replenishment draws on. It defaults to effectively unlimited so
    a test about the *demand* side isn't accidentally testing the supply gate.

    `ethel_locked` is separate and defaults to 0, so Ethel's fallback supply is
    opt-in: seeding it from `locked` would silently top up Heller in tests
    written to exercise a capped transfer.
    """
    aliases = {"ethel": "NJ(Ethel)", "heller": "NJ(Heller)", "ca": "CA", "cad": "CAD"}
    warehouses = {
        name: WarehouseStock(
            warehouse_id=name,
            warehouse_name=name,
            wholesale_locked_local=ethel_locked if name == "NJ(Ethel)" else locked,
        )
        for name in WAREHOUSES
    }
    for alias, value in stock_by_warehouse.items():
        stock = warehouses[aliases[alias]]
        buckets = value if isinstance(value, dict) else {"retail_saleable": value}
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


def context(warehouses=WAREHOUSES) -> RuleContext:
    return RuleContext(warehouses=list(warehouses))


def evaluate(product, warehouses=WAREHOUSES):
    return RetailCoverRule().evaluate(product, context(warehouses)) or []


def by_warehouse(decisions):
    return {d.to_warehouse: d for d in decisions}


# --- the arithmetic -------------------------------------------------------


def test_shortfall_is_days_times_regional_share_minus_available():
    """100/day → Heller must hold 14 × 70% × 100 = 980. With 500 on hand the
    gap is 480, which is exactly 20 cases of 24."""
    decisions = by_warehouse(evaluate(make_product(heller=500, ca=300)))

    heller = decisions["NJ(Heller)"]
    assert heller.details["required"] == 980
    assert heller.details["shortfall"] == 480
    assert heller.quantity_cases == 20
    assert heller.quantity == 480
    assert heller.details["daily_demand"] == 70
    assert heller.details["cover_days"] == pytest.approx(500 / 70, abs=0.01)


def test_ca_uses_its_own_window_and_share():
    """CA must hold 10 × 30% × 100 = 300."""
    decisions = by_warehouse(evaluate(make_product(heller=980, ca=0)))

    assert "NJ(Heller)" not in decisions
    ca = decisions["CA"]
    assert ca.details["required"] == 300
    assert ca.details["shortfall"] == 300
    assert (ca.quantity_cases, ca.quantity) == (13, 312)  # 300 rounds up to 13 cases


def test_quantity_rounds_up_to_whole_cases():
    """A gap of 481 must not ship as 20 cases (480) — it rounds up to 21."""
    decisions = by_warehouse(evaluate(make_product(heller=499, ca=300)))

    heller = decisions["NJ(Heller)"]
    assert heller.details["shortfall"] == 481
    assert heller.quantity_cases == 21
    assert heller.quantity == 504


def test_incoming_stock_closes_the_gap():
    """Both awaiting-receipt buckets are already on their way into that
    warehouse, so a product with stock arriving isn't short."""
    buckets = {
        "retail_saleable": 600,
        "retail_wait_receive": 300,
        "transfer_wait_receive": 80,
    }
    # 600 + 300 + 80 = 980, exactly the requirement.
    assert "NJ(Heller)" not in by_warehouse(evaluate(make_product(heller=buckets, ca=300)))

    # On-hand alone would leave it 380 short, so the incoming stock is what
    # made the difference.
    on_hand_only = by_warehouse(evaluate(make_product(heller=600, ca=300)))
    assert on_hand_only["NJ(Heller)"].details["shortfall"] == 380


def test_each_incoming_bucket_is_counted():
    decision = by_warehouse(
        evaluate(
            make_product(
                heller={
                    "retail_saleable": 100,
                    "retail_wait_receive": 200,
                    "transfer_wait_receive": 50,
                },
                ca=300,
            )
        )
    )["NJ(Heller)"]
    assert decision.details["available"] == 350


def test_ethel_stock_does_not_satisfy_the_heller_requirement():
    """Ethel is a bulk warehouse; goods have to sit in Heller to serve
    e-commerce orders, so stock at Ethel never closes a Heller gap."""
    decisions = by_warehouse(evaluate(make_product(ethel=10_000, heller=500, ca=300)))

    assert decisions["NJ(Heller)"].details["available"] == 500
    assert decisions["NJ(Heller)"].details["shortfall"] == 480


def test_no_decision_when_both_warehouses_are_covered():
    assert evaluate(make_product(heller=980, ca=300)) == []


def test_no_decision_when_nothing_sold_in_seven_days():
    """No sales means no requirement — and the API reports sentinel stockout
    figures for these rows that must never be read as real."""
    assert evaluate(make_product(avg_daily=0, heller=0, ca=0)) == []


def test_short_at_both_warehouses_produces_two_decisions():
    decisions = evaluate(make_product(heller=0, ca=0))
    assert {d.to_warehouse for d in decisions} == {"NJ(Heller)", "CA"}
    assert all(d.rule_id == "R1-retail-cover" for d in decisions)
    assert all(d.action == "REPLENISH_RETAIL" for d in decisions)


def test_warehouse_missing_from_the_pull_is_skipped():
    """Flagging a shortfall against a warehouse this account can't see would be
    noise; a warehouse that is present but empty for this product is a real
    shortfall."""
    decisions = evaluate(make_product(heller=0, ca=0), warehouses=["NJ(Heller)"])
    assert [d.to_warehouse for d in decisions] == ["NJ(Heller)"]


def test_missing_case_pack_means_no_cases_can_be_counted():
    """Without a case pack there is no way to round a need into whole cases, so
    nothing can be raised as a movement. No ranked product lacks one today
    (packs run 1–48), so this is a guard rather than a live path."""
    product = make_product(case_pack=0, heller=500, ca=300)
    assert evaluate(product) == []
    assert RetailCoverRule().assess(product, context())[0].blocked_reason == (
        BLOCKED_NO_LOCK
    )


def test_demand_shares_must_sum_to_one():
    """A mis-edited share would silently misstate every requirement."""
    with pytest.raises(ValueError, match="sum to 1.0"):
        RetailCoverRule(
            targets=[
                CoverTarget("NJ(Heller)", 14, 0.70),
                CoverTarget("CA", 10, 0.20),
            ]
        )


def test_targets_are_configurable():
    rule = RetailCoverRule(targets=[CoverTarget("CAD", 7, 1.0)])
    decisions = rule.evaluate(make_product(cad=0), context()) or []
    assert [d.to_warehouse for d in decisions] == ["CAD"]
    assert decisions[0].details["required"] == 700


def test_reason_states_the_numbers_it_used():
    heller = by_warehouse(evaluate(make_product(heller=500, ca=300)))["NJ(Heller)"]
    assert heller.reason == (
        "NJ(Heller) retail cover 7.1 days vs 14 required "
        "(70% of 100/day = 70/day); short 480 pcs; "
        "moving 20 cases from 1,000,000 locked at NJ(Heller)"
    )


# --- against real rows ----------------------------------------------------


def real_products_and_context(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    return products, build_context(products, warehouse_names(products))


def test_real_rows_produce_the_expected_decisions(raw_rows):
    products, ctx = real_products_and_context(raw_rows)
    rule = RetailCoverRule()

    produced = [d for p in products for d in (rule.evaluate(p, ctx) or [])]
    found = {(d.sku, d.to_warehouse): d for d in produced}

    # 99138-A/CA is a 5-case movement — under the old 10-case floor this SKU
    # would have been dropped; with the floor removed it's a normal decision.
    assert len(produced) == 5
    assert {
        (sku, wh): (d.quantity, d.quantity_cases) for (sku, wh), d in found.items()
    } == {
        ("RE89212-A", "CA"): (816, 34),
        ("60154-A", "CA"): (456, 19),
        ("30103-A", "CA"): (348, 29),
        ("24053-A", "CA"): (480, 20),
        ("99138-A", "CA"): (60, 5),
    }
    # Every one is CA feeding itself; Ethel only ever backs up Heller.
    assert {d.from_warehouse for d in produced} == {"CA"}


def test_heller_shortfalls_are_dropped_when_nothing_is_locked(raw_rows):
    """Every Heller shortfall in this fixture has zero locked wholesale stock,
    so none of them can be transferred — they are absent from the output but
    still visible through assess()."""
    products, ctx = real_products_and_context(raw_rows)
    rule = RetailCoverRule()

    heller_decisions = [
        d
        for p in products
        for d in (rule.evaluate(p, ctx) or [])
        if d.to_warehouse == "NJ(Heller)"
    ]
    assert heller_decisions == []

    blocked = [
        a
        for p in products
        for a in rule.assess(p, ctx)
        if a.warehouse == "NJ(Heller)"
    ]
    assert len(blocked) == 4
    assert all(a.blocked_reason == BLOCKED_NO_LOCK for a in blocked)
    assert all(not a.viable and a.shortfall > 0 for a in blocked)


def test_blocked_summary_reports_nothing_locked(raw_rows):
    products, _ = real_products_and_context(raw_rows)
    summary = blocked_summary(products, warehouse_names(products))
    assert set(summary) <= {BLOCKED_NO_LOCK}
    assert summary.get(BLOCKED_NO_LOCK, 0) > 0


def test_order_quantity_respects_cases_and_locked_stock(raw_rows):
    products, ctx = real_products_and_context(raw_rows)
    rule = RetailCoverRule()

    for product in products:
        for decision in rule.evaluate(product, ctx) or []:
            assert decision.quantity % product.case_pack == 0
            assert decision.quantity <= decision.details["source_available"]
            assert decision.details["cover_days"] < decision.details["required_days"]


# --- the supply side: locked wholesale stock -------------------------------


def test_nothing_locked_means_nothing_to_transfer():
    """Retail is replenished from wholesale stock locked at the same warehouse,
    so a shortfall with an empty locked pool cannot be acted on."""
    assert evaluate(make_product(locked=0, heller=0, ca=0)) == []


def test_locked_stock_caps_the_transfer_and_rounds_down():
    """A cap rounds down, so the transfer never exceeds what's locked or breaks
    a case: 300 locked at a pack of 24 moves 12 cases, not 13."""
    product = make_product(locked=300, heller=500, ca=300)
    heller = by_warehouse(evaluate(product))["NJ(Heller)"]

    assert heller.details["shortfall"] == 480
    assert heller.details["source_available"] == 300
    assert (heller.quantity_cases, heller.quantity) == (12, 288)
    assert heller.details["unfilled"] == 192


def test_locked_below_one_case_cannot_move():
    assert evaluate(make_product(locked=20, heller=500, ca=300)) == []


def test_ample_locked_stock_leaves_the_quantity_at_the_full_gap():
    heller = by_warehouse(evaluate(make_product(locked=10_000, heller=500, ca=300)))[
        "NJ(Heller)"
    ]
    assert (heller.quantity_cases, heller.quantity) == (20, 480)
    assert heller.details["unfilled"] == 0


def test_pending_approval_locks_do_not_count():
    """A lock awaiting approval can't be moved yet."""
    product = make_product(locked=0, heller=500, ca=300)
    for stock in product.warehouses.values():
        stock.wholesale_locked_local_pending = 5_000

    assert evaluate(product) == []


def test_locked_stock_is_read_from_the_shortfall_warehouse():
    """CA's locked pool can't serve a Heller shortfall."""
    # CA short by 300 with its own locked pool; Heller short by 480 with none.
    product = make_product(locked=0, heller=500, ca=0)
    product.warehouses["CA"].wholesale_locked_local = 10_000

    decisions = by_warehouse(evaluate(product))
    assert "NJ(Heller)" not in decisions
    assert decisions["CA"].details["source_available"] == 10_000


def test_assess_reports_blocked_shortfalls_that_evaluate_drops():
    product = make_product(locked=0, heller=0, ca=0)
    rule = RetailCoverRule()

    assert rule.evaluate(product, context()) is None
    assessments = rule.assess(product, context())
    assert {a.warehouse for a in assessments} == {"NJ(Heller)", "CA"}
    assert all(a.blocked_reason == BLOCKED_NO_LOCK for a in assessments)

    # 20 locked pieces at a pack of 24 rounds down to zero whole cases — some
    # stock is locked, but not even one case of it, so this is blocked too.
    sub_case = RetailCoverRule().assess(
        make_product(locked=20, heller=500, ca=300), context()
    )
    assert sub_case[0].blocked_reason == BLOCKED_NO_LOCK


def test_reason_names_the_locked_pool_it_draws_on():
    heller = by_warehouse(evaluate(make_product(locked=5_000, heller=500, ca=300)))[
        "NJ(Heller)"
    ]
    assert heller.reason.endswith("moving 20 cases from 5,000 locked at NJ(Heller)")

    capped = by_warehouse(evaluate(make_product(locked=300, heller=500, ca=300)))[
        "NJ(Heller)"
    ]
    assert capped.reason.endswith(
        "moving 12 cases from 300 locked at NJ(Heller) — 192 pcs still short"
    )


def test_reason_uses_a_singular_case_when_only_one_moves():
    """A one-case movement survives only as the small leg of a split, since the
    floor is judged on the whole need."""
    product = make_product(locked=264, ethel_locked=24, heller=692, ca=300)
    ethel = [d for d in evaluate(product) if d.from_warehouse == "NJ(Ethel)"][0]
    assert ethel.quantity_cases == 1
    assert "moving 1 case from 24 locked at NJ(Ethel)" in ethel.reason


# --- source priority: Heller first, then Ethel -----------------------------


def sources(decisions):
    return [(d.from_warehouse, d.quantity_cases) for d in decisions]


def test_heller_is_served_from_its_own_pool_when_it_can_be():
    """Heller→Heller is the shorter move, so its own locked stock goes first."""
    decisions = evaluate(make_product(locked=10_000, ethel_locked=10_000, heller=500, ca=300))
    heller = [d for d in decisions if d.to_warehouse == "NJ(Heller)"]

    assert sources(heller) == [("NJ(Heller)", 20)]


def test_ethel_serves_heller_when_heller_has_nothing_locked():
    product = make_product(locked=0, ethel_locked=10_000, heller=500, ca=300)
    decisions = [d for d in evaluate(product) if d.to_warehouse == "NJ(Heller)"]

    assert sources(decisions) == [("NJ(Ethel)", 20)]
    assert decisions[0].details["source_available"] == 10_000


def test_a_need_splits_across_both_pools_shortest_move_first():
    """Heller covers what it can (12 cases of its 300 locked), Ethel the rest."""
    product = make_product(locked=300, ethel_locked=10_000, heller=500, ca=300)
    decisions = [d for d in evaluate(product) if d.to_warehouse == "NJ(Heller)"]

    assert sources(decisions) == [("NJ(Heller)", 12), ("NJ(Ethel)", 8)]
    assert sum(d.quantity for d in decisions) == 480  # the whole 20-case need
    assert all(d.details["unfilled"] == 0 for d in decisions)
    assert all(d.details["need_cases"] == 20 for d in decisions)


def test_ethel_never_serves_ca():
    """NJ→CA isn't the short hop the priority is about."""
    product = make_product(locked=0, ethel_locked=10_000, heller=980, ca=0)
    assert evaluate(product) == []


# --- no minimum-size floor --------------------------------------------------
#
# An earlier version dropped a movement under 10 cases as "not worth the
# labor" — removed (see the module docstring): any amount that rounds up to
# at least one whole case is raised, down to a single case.


def test_a_small_need_still_produces_a_decision():
    """9 cases: 216 pcs at a pack of 24, from a 212-pc gap — still moved."""
    product = make_product(avg_daily=100, heller=768, ca=300)
    assert RetailCoverRule().assess(product, context())[0].need_cases == 9
    heller = by_warehouse(evaluate(product))["NJ(Heller)"]
    assert heller.quantity_cases == 9


def test_a_single_case_need_still_produces_a_decision():
    """A 24-pc gap is exactly 1 case of 24 — the smallest possible movement."""
    product = make_product(avg_daily=100, heller=956, ca=300)
    heller = by_warehouse(evaluate(product))["NJ(Heller)"]
    assert heller.quantity_cases == 1


def test_a_need_can_split_across_both_pools_even_when_each_leg_is_small():
    """A 12-case need split 6/6 keeps both rows — this was already true before
    the floor was removed, since the floor (when there was one) was judged on
    the whole need, not on each movement."""
    product = make_product(locked=144, ethel_locked=144, heller=692, ca=300)
    decisions = [d for d in evaluate(product) if d.to_warehouse == "NJ(Heller)"]

    assert sources(decisions) == [("NJ(Heller)", 6), ("NJ(Ethel)", 6)]
    assert sum(d.quantity_cases for d in decisions) == 12


def test_a_small_split_still_produces_decisions_for_what_is_available():
    """Locked stock caps each leg at 4 cases (96 pcs / 24) — 8 of the 12-case
    need gets moved, the rest is reported as unfilled rather than dropped."""
    product = make_product(locked=96, ethel_locked=96, heller=692, ca=300)
    decisions = [d for d in evaluate(product) if d.to_warehouse == "NJ(Heller)"]

    assert sources(decisions) == [("NJ(Heller)", 4), ("NJ(Ethel)", 4)]
    assert all(d.details["unfilled"] == 96 for d in decisions)


def test_every_decision_names_its_source():
    product = make_product(locked=10_000, ethel_locked=10_000, heller=0, ca=0)
    assert all(d.from_warehouse for d in evaluate(product))


def test_a_region_selling_under_one_a_day_gets_no_transfer():
    """2/day nationally: Heller's 70% is 1.4/day (transfer), CA's 30% is 0.6/day (none)."""
    product = make_product(avg_daily=2.0, case_pack=1.0)
    decisions = RetailCoverRule(min_region_daily=1.0).evaluate(product, context()) or []
    assert {d.to_warehouse for d in decisions} == {"NJ(Heller)"}
    assert {d.to_warehouse for d in evaluate(product)} == {"NJ(Heller)", "CA"}
