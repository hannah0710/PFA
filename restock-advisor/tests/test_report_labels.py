"""Chinese action labels.

The expected strings are written out literally here rather than composed from
the same pieces the implementation uses — a test that builds the label the same
way the code does would pass even if both were wrong.
"""

import pytest

from restock_advisor.models import Decision
from restock_advisor.rank import rank_by_sales
from restock_advisor.report.labels import chinese_action
from restock_advisor.rules.base import RuleContext
from restock_advisor.rules.lock_cover import LockCoverRule
from restock_advisor.rules.retail_cover import RetailCoverRule
from restock_advisor.wash import warehouse_names, wash_rows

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
