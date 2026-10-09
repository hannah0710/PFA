"""Chinese action labels.

The expected strings are written out literally here rather than composed from
the same pieces the implementation uses — a test that builds the label the same
way the code does would pass even if both were wrong.
"""

import pytest

from pfa_tools.tools.restock.models import Decision
from pfa_tools.tools.restock.rank import rank_by_sales
from pfa_tools.tools.restock.report.labels import chinese_action, listing_alert_zh
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.lock_cover import LockCoverRule
from pfa_tools.tools.restock.rules.retail_cover import RetailCoverRule
from pfa_tools.tools.restock.wash import warehouse_names, wash_rows

#: Exactly the nine labels supplied, verbatim.
SUPPLIED_LABELS = {
    "洛杉矶现货锁定",
    "洛杉矶期货锁定",
    "洛杉矶锁定库存转电商仓",
    "Ethel期货锁定",
    "Ethel锁定库存转电商仓",
    "Ethel现货锁定",
    "Heller锁定库存转电商仓",
    "Heller现货锁定",
    "Heller期货锁定",
}


def decision(action, warehouse, pool=None) -> Decision:
    return Decision(
        sku="TEST-1",
        product_id="p1",
        action=action,
        from_warehouse=warehouse,
        source_pool=pool,
    )


@pytest.mark.parametrize(
    "action,warehouse,pool,expected",
    [
        ("LOCK_STOCK", "CA", "on-hand", "洛杉矶现货锁定"),
        ("LOCK_STOCK", "CA", "expected", "洛杉矶期货锁定"),
        ("REPLENISH_RETAIL", "CA", None, "洛杉矶锁定库存转电商仓"),
        ("LOCK_STOCK", "NJ(Ethel)", "on-hand", "Ethel现货锁定"),
        ("LOCK_STOCK", "NJ(Ethel)", "expected", "Ethel期货锁定"),
        ("REPLENISH_RETAIL", "NJ(Ethel)", None, "Ethel锁定库存转电商仓"),
        ("LOCK_STOCK", "NJ(Heller)", "on-hand", "Heller现货锁定"),
        ("LOCK_STOCK", "NJ(Heller)", "expected", "Heller期货锁定"),
        ("REPLENISH_RETAIL", "NJ(Heller)", None, "Heller锁定库存转电商仓"),
    ],
)
def test_every_combination_maps_to_its_label(action, warehouse, pool, expected):
    assert chinese_action(decision(action, warehouse, pool)) == expected


def test_a_late_shipment_lock_is_still_the_supplied_label():
    """Locking a late shipment is the same ERP operation; the lateness goes in
    the live-stream column, not an invented tenth label."""
    assert chinese_action(decision("LOCK_STOCK", "NJ(Ethel)", "expected-late")) == (
        "Ethel期货锁定"
    )


def test_listing_alert_names_the_stockout_window():
    late = Decision(
        sku="TEST-1",
        product_id="p1",
        action="LOCK_STOCK",
        from_warehouse="CA",
        source_pool="expected-late",
        listing_risk=True,
        arrival_date="2026-11-15",
        details={"stockout_gap_days": 12.4},
    )
    assert listing_alert_zh(late) == (
        "期货 11-15 到货，预计 11-03 起断货约 12 天，请调整直播间 listing"
    )


def test_listing_alert_is_blank_for_an_in_time_lock():
    assert listing_alert_zh(decision("LOCK_STOCK", "CA", "expected")) == ""


def test_the_nine_labels_are_exactly_the_ones_supplied():
    produced = {
        chinese_action(decision(action, warehouse, pool))
        for warehouse in ("CA", "NJ(Ethel)", "NJ(Heller)")
        for action, pool in (
            ("LOCK_STOCK", "on-hand"),
            ("LOCK_STOCK", "expected"),
            ("REPLENISH_RETAIL", None),
        )
    }
    assert produced == SUPPLIED_LABELS


def test_an_unmapped_combination_is_blank_rather_than_guessed():
    """A blank cell is visible and safe; an invented label would be acted on."""
    assert chinese_action(decision("LOCK_STOCK", "CAD", "on-hand")) == ""
    assert chinese_action(decision("SOMETHING_NEW", "CA", "on-hand")) == ""
    assert chinese_action(decision("LOCK_STOCK", None, "on-hand")) == ""
    # A lock with no pool would otherwise produce a half-built "洛杉矶".
    assert chinese_action(decision("LOCK_STOCK", "CA", None)) == ""


def test_every_real_decision_gets_a_label(raw_rows):
    products = rank_by_sales(wash_rows(raw_rows))
    context = RuleContext(warehouses=warehouse_names(products))
    decisions = [
        d
        for rule in (RetailCoverRule(), LockCoverRule())
        for p in products
        for d in (rule.evaluate(p, context) or [])
    ]

    assert decisions
    labels = {chinese_action(d) for d in decisions}
    assert "" not in labels
    assert labels <= SUPPLIED_LABELS


def test_release_and_cross_region_labels():
    assert chinese_action(decision("RELEASE_LOCK", "NJ(Ethel)", "locked-local")) == "Ethel锁定库存释放"
    assert chinese_action(decision("RELEASE_LOCK", "CA", "locked-expected")) == "洛杉矶锁定库存释放"
    east_west = Decision(sku="T", product_id="p1", action="CROSS_REGION_TRANSFER",
                         from_warehouse="NJ(Ethel)", to_warehouse="CA")
    west_east = Decision(sku="T", product_id="p1", action="CROSS_REGION_TRANSFER",
                         from_warehouse="CA", to_warehouse="NJ")
    assert chinese_action(east_west) == "美东调美西"
    assert chinese_action(west_east) == "美西调美东"


def test_hint_wording():
    from pfa_tools.tools.restock.report.labels import hint_text_zh
    from pfa_tools.tools.restock.rules.release import ReleaseHint

    delisted = ReleaseHint("delisted", "p1", "T", "NJ", locked=3600, suggested_release=3600)
    assert hint_text_zh(delisted) == "疑似下架，已锁定 3,600 件，建议释放 3,600 件（请确认后操作）"
    production = ReleaseHint("production", "p1", "T", "CA", locked=9000, suggested_release=6840)
    assert "请增加生产单" in hint_text_zh(production)


def test_cross_region_note_lands_on_the_destination():
    from pfa_tools.tools.restock.report.labels import cross_region_notes_zh

    rows = [
        Decision(sku="T", product_id="p1", action="CROSS_REGION_TRANSFER",
                 from_warehouse="NJ(Ethel)", to_warehouse="CA", quantity_cases=60),
        Decision(sku="T", product_id="p1", action="CROSS_REGION_TRANSFER",
                 from_warehouse="NJ(Heller)", to_warehouse="CA", quantity_cases=40),
    ]
    assert cross_region_notes_zh(rows) == {("p1", "CA"): "已建议美东调美西 100 箱"}
