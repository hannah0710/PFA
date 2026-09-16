"""Ranking, the empty rule engine, and the workbook's internal consistency."""

import copy

import openpyxl

from restock_advisor.rank import active_count, rank_by_sales, top_n
from restock_advisor.report.workbook import build_manifest, write_workbook
from restock_advisor.rules import engine
from restock_advisor.rules.priority import (
    assess_priorities,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
)
from restock_advisor.wash import warehouse_names, wash_rows


def test_ranks_by_seven_day_sales(raw_rows):
    ranked = rank_by_sales(wash_rows(raw_rows))
    assert [p.sku for p in ranked[:3]] == ["RE89212-A", "60154-A", "30103-A"]
    assert ranked[0].sales_past_7d == 3825


def test_ties_break_deterministically(raw_rows):
    rows = copy.deepcopy(raw_rows[:3])
    for index, row in enumerate(rows):
        row["quantitySalePast7"] = 100
        row["quantitySalePast30"] = 400
        row["productNumber"] = f"SKU-{'CBA'[index]}"

    order = [p.sku for p in rank_by_sales(wash_rows(rows))]
    assert order == ["SKU-A", "SKU-B", "SKU-C"]


def test_active_count_reports_real_sellers(raw_rows):
    rows = copy.deepcopy(raw_rows)
    rows[0]["quantitySalePast7"] = 0
    products = wash_rows(rows)
    assert active_count(products) == len(products) - 1


def test_top_n_never_exceeds_available(raw_rows):
    products = wash_rows(raw_rows)
    assert len(top_n(products, 500)) == len(products)


def test_top_n_of_none_means_every_product(raw_rows):
    """`--top` omitted (the CLI default) — no cap at all, not a silent 200."""
    products = wash_rows(raw_rows)
    assert top_n(products, None) == rank_by_sales(products)


def test_registered_rules_run_from_the_registry(raw_rows):
    """Importing the rules package is what populates the registry, so a rule
    added there reaches `run()` without any CLI change."""
    products = wash_rows(raw_rows)
    assert "R1-retail-cover" in {rule.rule_id for rule in engine.REGISTRY}
    assert engine.run(products, warehouse_names(products))


def test_engine_with_no_rules_produces_nothing(raw_rows):
    products = wash_rows(raw_rows)
    assert engine.run(products, warehouse_names(products), rules=[]) == []


def test_decisions_carry_the_products_sales_rank(raw_rows):
    """Every decision is stamped with its product's 1-based sales rank (best
    seller = 1) from the same ordering `top_n`/the Top Sellers sheet use — a
    rule doesn't have to compute this itself (see rules/engine.py)."""
    products = rank_by_sales(wash_rows(raw_rows))
    ranks = {p.product_id: i for i, p in enumerate(products, start=1)}
    decisions = engine.run(products, warehouse_names(products))
    assert decisions  # this fixture has real gaps
    assert all(d.sales_rank == ranks[d.product_id] for d in decisions)


def test_workbook_totals_match_their_warehouse_columns(tmp_path, raw_rows):
    """Catches a dropped or double-counted warehouse in the output layer."""
    products = top_n(wash_rows(raw_rows), 200)
    warehouses = warehouse_names(products)
    path = write_workbook(
        tmp_path / "decisions.xlsx",
        products,
        warehouses,
        [],
        build_manifest(
            products=products,
            warehouses=warehouses,
            total_available=1611,
            active=active_count(products),
            top_n=200,
            filter_="{}",
            source="test",
        ),
    )

    sheet = openpyxl.load_workbook(path)["Top Sellers"]
    group_labels = [c.value for c in sheet[1]]
    lead_labels = [c.value for c in sheet[1] if c.value][: 17]

    def group_columns(label: str) -> range:
        start = group_labels.index(label) + 1
        return range(start, start + len(warehouses))

    total_col = lead_labels.index("Retail Saleable (all WH)") + 1
    locked_col = lead_labels.index("Locked (all WH)") + 1

    for row in range(3, 3 + len(products)):
        saleable = sum(
            sheet.cell(row, col).value or 0 for col in group_columns("Retail Saleable")
        )
        assert sheet.cell(row, total_col).value == saleable

        locked = sum(
            sheet.cell(row, col).value or 0
            for label in ("Locked Local WH", "Locked Transfer", "Locked Expected")
            for col in group_columns(label)
        )
        assert sheet.cell(row, locked_col).value == locked


def test_manifest_priority_counts_surface_on_the_run_info_sheet(tmp_path, raw_rows):
    """The counts printed to the console (cli.py) and the Run Info sheet are the
    same dict — this just locks in that `build_manifest` actually writes it."""
    products = top_n(wash_rows(raw_rows), 200)
    warehouses = warehouse_names(products)
    decisions = engine.run(products, warehouses)
    priorities = assess_priorities(products, warehouses)
    index = index_by_product_region(priorities)
    action_tiers = decision_tier_counts(decisions, index)
    attention_tiers = attention_tier_counts(priorities)
    assert action_tiers or attention_tiers  # this fixture has real gaps

    manifest = build_manifest(
        products=products,
        warehouses=warehouses,
        total_available=1611,
        active=active_count(products),
        top_n=200,
        filter_="{}",
        source="test",
        decisions=len(decisions),
        priority_counts={
            **{f"Actions {t}": n for t, n in action_tiers.items() if t},
            **{f"Attention {t}": n for t, n in attention_tiers.items() if t},
        },
    )
    path = write_workbook(
        tmp_path / "decisions.xlsx", products, warehouses, decisions, manifest, priorities
    )
    run_info = openpyxl.load_workbook(path)["Run Info"]
    fields = {run_info.cell(r, 1).value for r in range(2, run_info.max_row + 1)}
    assert any(f.startswith("Priority — Actions") or f.startswith("Priority — Attention") for f in fields)


def test_workbook_says_why_the_actions_sheet_is_empty(tmp_path, raw_rows):
    products = wash_rows(raw_rows)
    path = write_workbook(
        tmp_path / "decisions.xlsx",
        products,
        warehouse_names(products),
        [],
        {"Generated": "test"},
    )
    actions = openpyxl.load_workbook(path)["Actions"]
    assert "No decision rules" in actions.cell(2, 1).value
