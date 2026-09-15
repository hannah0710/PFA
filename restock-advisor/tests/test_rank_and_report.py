"""Ranking, the empty rule engine, and the workbook's internal consistency."""

import copy

import openpyxl

from restock_advisor.rank import active_count, rank_by_sales, top_n
from restock_advisor.report.workbook import build_manifest, write_workbook
from restock_advisor.rules import engine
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


def test_registered_rules_run_from_the_registry(raw_rows):
    """Importing the rules package is what populates the registry, so a rule
    added there reaches `run()` without any CLI change."""
    products = wash_rows(raw_rows)
    assert "R1-retail-cover" in {rule.rule_id for rule in engine.REGISTRY}
    assert engine.run(products, warehouse_names(products))


def test_engine_with_no_rules_produces_nothing(raw_rows):
    products = wash_rows(raw_rows)
    assert engine.run(products, warehouse_names(products), rules=[]) == []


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
