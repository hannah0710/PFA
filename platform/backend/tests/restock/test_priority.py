"""Urgency tiers (PX/P0/P1/P2) layered on R1 (transfer) and R2 (lock).

Synthetic cases use round numbers (case_pack=1 unless a test is specifically
about case-pack rounding) so the day-count and PX-supply arithmetic can be
checked by hand. `CA` is used for most single-warehouse cases; a couple of NJ
cases check that the PX supply check sums Heller + Ethel, matching what R1
can actually draw on.
"""

import pytest

from pfa_tools.tools.restock.models import ProductRow, WarehouseStock
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.lock_cover import ACTION as LOCK_STOCK, LockCoverRule
from pfa_tools.tools.restock.rules.priority import (
    P0,
    P1,
    P2,
    PX,
    assess_priorities,
    attention_rows,
    index_by_product_region,
    priority_for_decision,
)
from pfa_tools.tools.restock.rules.retail_cover import ACTION as REPLENISH_RETAIL, RetailCoverRule

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA"]
ALIASES = {"ethel": "NJ(Ethel)", "heller": "NJ(Heller)", "ca": "CA"}


def make_product(avg_daily=100.0, case_pack=1.0, **per_warehouse) -> ProductRow:
    """A product selling `avg_daily` a day. Each keyword is a warehouse alias
    mapping to a dict of stock fields, so a test says exactly which pool it is
    exercising."""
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


def priorities(product, warehouses=WAREHOUSES):
    return assess_priorities([product], warehouses)


def ca_priority(product):
    return next(p for p in priorities(product) if p.region == "CA")


def nj_priority(product):
    return next(p for p in priorities(product) if p.region == "NJ")


# --- no gap, no sales -------------------------------------------------------


def test_no_sales_produces_nothing():
    product = make_product(avg_daily=0, ca={"retail_saleable": 0})
    assert assess_priorities([product], WAREHOUSES) == []


def test_full_cover_both_sides_produces_no_region_row():
    """Enough retail stock and enough locked coverage: no gap on either side,
    so there is nothing to prioritize — not even a blank-priority row."""
    product = make_product(
        avg_daily=100.0,
        heller={"retail_saleable": 10_000, "wholesale_locked_local": 10_000},
        ca={"retail_saleable": 10_000, "wholesale_locked_local": 10_000},
    )
    assert priorities(product) == []


# --- transfer (R1) tiers, CA (single-warehouse region) ----------------------


def test_transfer_p0_under_three_days():
    # required = 10 * 0.30 * 100 = 300; available 60 -> cover_days 2.0
    product = make_product(
        avg_daily=100.0,
        ca={"retail_saleable": 60, "wholesale_locked_local": 1_000},
    )
    result = ca_priority(product)
    assert result.transfer_priority == P0
    assert result.transfer_assessment.viable


def test_transfer_p1_between_three_and_seven_days():
    # available 150 -> cover_days 5.0
    product = make_product(
        avg_daily=100.0,
        ca={"retail_saleable": 150, "wholesale_locked_local": 1_000},
    )
    assert ca_priority(product).transfer_priority == P1


def test_transfer_p2_at_or_above_seven_days_but_still_short():
    # available 280 -> cover_days 9.33, still short of the 10-day target
    product = make_product(
        avg_daily=100.0,
        ca={"retail_saleable": 280, "wholesale_locked_local": 1_000},
    )
    assert ca_priority(product).transfer_priority == P2


def test_transfer_px_when_locked_source_cant_cover_a_week():
    """Same cover_days as the P0 case (2.0), but CA has almost nothing locked
    to actually move — PX overrides the day-count classification entirely."""
    product = make_product(
        avg_daily=100.0,
        ca={"retail_saleable": 60, "wholesale_locked_local": 100},  # < 7*30=210
    )
    result = ca_priority(product)
    assert result.transfer_priority == PX


def test_viable_px_transfer_still_needs_attention():
    """A PX side can still be viable (something real rounded up to a case —
    see the previous test: CA moves 100 cases here). That movement doesn't
    make the gap go away, so it's flagged the same as a blocked one, not
    treated as handled."""
    product = make_product(
        avg_daily=100.0,
        ca={"retail_saleable": 60, "wholesale_locked_local": 100},  # < 7*30=210
    )
    result = ca_priority(product)
    assert result.transfer_priority == PX
    assert result.transfer_assessment.viable  # a real 100-case movement exists
    assert result.transfer_needs_attention
    assert result.needs_attention


def test_transfer_px_sums_heller_and_ethel():
    """NJ's supply chain is Heller then Ethel; PX asks whether the *combined*
    pool clears a week of demand, not either warehouse alone."""
    # NJ share 0.70 -> daily demand 70; PX line is 7*70 = 490.
    product = make_product(
        avg_daily=100.0,
        heller={"retail_saleable": 100, "wholesale_locked_local": 200},
        ethel={"wholesale_locked_local": 200},
    )
    # Heller(200) + Ethel(200) = 400 < 490 -> PX, even though neither term
    # alone looks dramatically small.
    assert nj_priority(product).transfer_priority == PX

    product_ok = make_product(
        avg_daily=100.0,
        heller={"retail_saleable": 100, "wholesale_locked_local": 300},
        ethel={"wholesale_locked_local": 300},
    )
    assert nj_priority(product_ok).transfer_priority != PX


# --- lock (R2) tiers, CA -----------------------------------------------------


def test_lock_p0_under_fourteen_days():
    # required = 60 * 0.30 * 100 = 1800; coverage comes from already-locked
    # stock (wholesale_locked_local, counted toward `cover_days`), not from
    # `wholesale_saleable` — that field is *unlocked*, i.e. not yet
    # committed, so it feeds the PX supply check instead. coverage 200 ->
    # cover_days 6.67; source (unlocked) 300 >= 7*30=210, so not PX.
    product = make_product(
        avg_daily=100.0,
        ca={"wholesale_locked_local": 200, "wholesale_saleable": 300},
    )
    result = ca_priority(product)
    assert result.lock_priority == P0
    assert result.lock_assessment.viable


def test_lock_p1_between_fourteen_and_thirty_days():
    # coverage 600 -> cover_days 20.0
    product = make_product(
        avg_daily=100.0,
        ca={"wholesale_locked_local": 600, "wholesale_saleable": 300},
    )
    assert ca_priority(product).lock_priority == P1


def test_lock_p2_at_or_above_thirty_days_with_ample_supply():
    # coverage 1500 -> cover_days 50.0, still short of the 60-day target;
    # unlocked supply 300 is plenty above the 7-day (210) line.
    product = make_product(
        avg_daily=100.0,
        ca={"wholesale_locked_local": 1500, "wholesale_saleable": 300},
    )
    assert ca_priority(product).lock_priority == P2


def test_lock_px_overrides_a_comfortable_looking_cover_days():
    """Coverage alone reads P2 (cover_days 50) — plenty of already-locked
    stock — but almost nothing is left *unlocked* to lock next. Once that's
    gone, the wholesale team is starting the next cycle from zero, so this is
    PX regardless of how healthy today's cover_days looks."""
    product = make_product(
        avg_daily=100.0,
        ca={"wholesale_locked_local": 1500, "wholesale_saleable": 50},  # < 210
    )
    result = ca_priority(product)
    assert result.lock_priority == PX
    # The 50 unlocked pieces still round up to 50 cases and get locked (a
    # real, viable decision) — PX flags that it isn't enough, not that
    # nothing happened.
    assert result.lock_assessment.viable
    assert result.lock_needs_attention


def test_lock_px_when_nothing_unlocked_is_left():
    product = make_product(avg_daily=100.0, ca={})
    result = ca_priority(product)
    assert result.lock_priority == PX
    assert not result.lock_assessment.viable  # nothing to lock at all


# --- PX vs. R1/R2's own "did anything round up to a case" check are
# --- independent questions --------------------------------------------------


def test_p0_can_still_be_blocked_by_case_pack_rounding():
    """Plenty of source relative to weekly demand (not PX) and a critical
    cover_days (P0) — but the case pack is big enough that the source rounds
    *down* to zero whole cases, so R1 has nothing it can actually move. PX
    and `needs_attention` are different questions: this is P0 *and* blocked,
    with no case-count floor involved — R1/R2 no longer have one."""
    # daily demand 30; 7-day PX line is 210. Source 250 clears it (not PX),
    # but at a 300-pack it rounds down to 0 cases — nothing to move.
    # required 300, available 60 -> cover_days 2.0 (P0 band).
    product = make_product(
        avg_daily=100.0,
        case_pack=300.0,
        ca={"retail_saleable": 60, "wholesale_locked_local": 250},
    )
    result = ca_priority(product)
    assert result.transfer_priority == P0
    assert not result.transfer_assessment.viable  # 250 // 300 = 0 whole cases
    assert result.needs_attention


def test_genuine_px_is_also_blocked():
    product = make_product(avg_daily=100.0, ca={"retail_saleable": 60})
    result = ca_priority(product)
    assert result.transfer_priority == PX
    assert not result.transfer_assessment.viable
    assert result.needs_attention


# --- combined priority and needs_attention ----------------------------------


def test_combined_takes_the_more_urgent_of_the_two_and_px_ranks_last():
    # Transfer: P2 (ample, viable). Lock: PX (nothing unlocked left).
    product = make_product(
        avg_daily=100.0,
        ca={
            "retail_saleable": 280,
            "wholesale_locked_local": 1_000,  # transfer source, well clear of PX
            # no wholesale_saleable/expected -> lock source is 0 -> PX
        },
    )
    result = ca_priority(product)
    assert result.transfer_priority == P2
    assert result.lock_priority == PX
    assert result.combined == P2  # P2 outranks PX, even though PX sounds worse

    # But the lock side is still genuinely stuck, so it still needs a look —
    # a reader trusting only `combined` would miss it.
    assert result.needs_attention


def test_needs_attention_is_false_when_both_sides_are_viable():
    product = make_product(
        avg_daily=100.0,
        ca={
            "retail_saleable": 60,
            "wholesale_locked_local": 1_000,
            "wholesale_saleable": 300,
        },
    )
    result = ca_priority(product)
    assert not result.needs_attention


# --- wiring into decisions ----------------------------------------------------


def test_priority_for_decision_matches_the_rule_that_produced_it():
    product = make_product(
        avg_daily=100.0,
        ca={
            "retail_saleable": 60,  # transfer: available 60 -> cover_days 2.0 -> P0
            "wholesale_locked_local": 250,  # transfer source (>=210) + lock coverage
            "wholesale_locked_expected": 500,  # lock coverage only
            # lock coverage = 60 + 250 + 500 = 810 -> cover_days 27.0 -> P1
            "wholesale_saleable": 600,  # lock's unlocked source (>=210) + its pool
        },
    )
    context = RuleContext(warehouses=WAREHOUSES)
    transfer_decisions = RetailCoverRule().evaluate(product, context) or []
    lock_decisions = LockCoverRule().evaluate(product, context) or []

    index = index_by_product_region(priorities(product))
    assert priority_for_decision(transfer_decisions[0], index) == P0
    assert lock_decisions[0].action == LOCK_STOCK
    assert priority_for_decision(lock_decisions[0], index) == P1


def test_attention_rows_filters_to_blocked_regions_only():
    # `stuck` leaves NJ(Heller)/NJ(Ethel) untouched too, so it is blocked in
    # both regions; that is fine, the assertion only cares that it appears.
    stuck = make_product(avg_daily=100.0, ca={"retail_saleable": 60})  # PX, blocked
    healthy = make_product(
        avg_daily=100.0,
        # NJ fully covered on both sides, so only the CA leg below is in play.
        heller={"retail_saleable": 10_000, "wholesale_locked_local": 10_000},
        ca={
            "retail_saleable": 60,
            "wholesale_locked_local": 1_000,
            "wholesale_saleable": 300,
        },
    )
    stuck.product_id, stuck.sku = "stuck", "STUCK-1"
    healthy.product_id, healthy.sku = "healthy", "HEALTHY-1"

    all_priorities = assess_priorities([stuck, healthy], WAREHOUSES)
    flagged = attention_rows(all_priorities)
    assert {p.product_id for p in flagged} == {"stuck"}


def test_sales_rank_numbers_by_the_order_given():
    """`assess_priorities` doesn't re-sort — it labels each product with its
    1-based position in the sequence it was handed, same numbering as
    `rank.rank_by_sales`/the Top Sellers sheet, so the caller is expected to
    have already sorted by 7-day sales."""
    first = make_product(avg_daily=100.0, ca={"retail_saleable": 60})
    second = make_product(avg_daily=100.0, ca={"retail_saleable": 60})
    first.product_id, first.sku = "first", "FIRST-1"
    second.product_id, second.sku = "second", "SECOND-1"

    all_priorities = assess_priorities([first, second], WAREHOUSES)
    ranks = {p.sku: p.sales_rank for p in all_priorities}
    assert ranks["FIRST-1"] == 1
    assert ranks["SECOND-1"] == 2


# --- bridge locks (expected locks that haven't landed) ----------------------


@pytest.mark.parametrize(
    "usable, tier", [(0, "P0"), (89, "P0"), (90, "P1"), (209, "P1"), (210, "P2")]
)
def test_a_bridge_lock_is_tiered_on_how_soon_the_shelf_empties(usable, tier):
    """CA sells 30/day: under 3 days is P0, under 7 P1 — the transfer tiers."""
    product = make_product(
        ca={"wholesale_locked_expected": 3000, "retail_saleable": usable, "wholesale_saleable": 5000}
    )
    entry = ca_priority(product)
    assert entry.lock_priority == tier
    [d] = entry.lock_assessment.decisions
    assert priority_for_decision(d, index_by_product_region([entry])) == tier


def test_a_bridge_lock_is_px_when_saleable_stock_is_under_a_week():
    """Expected stock doesn't count as supply here: it's what we wait for."""
    product = make_product(
        ca={"wholesale_locked_expected": 3000, "wholesale_saleable": 100, "wholesale_expected": 9000}
    )
    entry = ca_priority(product)
    assert entry.lock_priority == PX and entry.lock_needs_attention


def test_a_short_shelf_raises_a_calm_two_month_gap():
    """50 of 60 days covered would be P2, but nothing is in the building."""
    product = make_product(ca={"wholesale_locked_expected": 1500, "wholesale_saleable": 5000})
    assert ca_priority(product).lock_priority == "P0"
