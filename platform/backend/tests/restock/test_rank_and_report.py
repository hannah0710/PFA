"""Ranking, the empty rule engine, and the workbook's internal consistency."""

import copy

import openpyxl

from pfa_tools.tools.restock.rank import active_count, rank_by_sales, top_n
from pfa_tools.tools.restock.report.workbook import build_manifest, write_workbook
from pfa_tools.tools.restock.rules import engine
from pfa_tools.tools.restock.rules.priority import (
    assess_priorities,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
)
from pfa_tools.tools.restock.wash import warehouse_names, wash_rows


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


def _late_lock(product) -> "Decision":
    from pfa_tools.tools.restock.models import Decision

    return Decision(
        sku=product.sku,
        product_id=product.product_id,
        action="LOCK_STOCK",
        quantity=480,
        quantity_cases=20,
        from_warehouse="NJ(Ethel)",
        to_warehouse="NJ",
        source_pool="expected-late",
        listing_risk=True,
        arrival_date="2026-11-15",
        sales_rank=1,
        details={"cover_days": 17.1, "arrival_days": 40, "stockout_gap_days": 22.9},
    )


def test_late_locks_surface_on_actions_and_the_listing_sheet(tmp_path, raw_rows):
    from pfa_tools.tools.restock.rules.lock_cover import listing_alerts

    products = rank_by_sales(wash_rows(raw_rows))
    late = _late_lock(products[0])
    listing = listing_alerts([late])
    path = write_workbook(
        tmp_path / "decisions.xlsx",
        products,
        warehouse_names(products),
        [late],
        {"Generated": "test"},
        listing=listing,
    )
    book = openpyxl.load_workbook(path)

    actions = book["Actions"]
    headers = [c.value for c in actions[1]]
    hint = actions.cell(2, headers.index("直播提示") + 1).value
    assert hint == "期货 11-15 到货，预计 10-23 起断货约 23 天，请调整直播间 listing"
    # The ERP operation is unchanged — only the hint column says it's late.
    assert actions.cell(2, headers.index("操作类型") + 1).value == "Ethel期货锁定"

    sheet = book["Listing 调整"]
    headers = [c.value for c in sheet[1]]
    row = {h: sheet.cell(2, i + 1).value for i, h in enumerate(headers)}
    # Shown as 货号: RE89212-A → RE89212.
    from pfa_tools.tools.restock.products import item_code
    assert row["货号"] == item_code(products[0].sku)
    assert row["预计断货日"] == "2026-10-23"
    assert row["期货到货日"] == "2026-11-15"
    assert row["Cases"] == 20


def test_listing_sheet_says_when_there_is_nothing_to_adjust(tmp_path, raw_rows):
    products = wash_rows(raw_rows)
    path = write_workbook(
        tmp_path / "decisions.xlsx",
        products,
        warehouse_names(products),
        [],
        {"Generated": "test"},
    )
    sheet = openpyxl.load_workbook(path)["Listing 调整"]
    assert "no listing to adjust" in sheet.cell(2, 1).value


def test_hints_sheet_and_status_columns(tmp_path, raw_rows):
    from pfa_tools.tools.restock import velocity
    from pfa_tools.tools.restock.rules.release import ReleaseHint
    from pfa_tools.tools.restock.wash import exclude_jewelry

    products, _ = exclude_jewelry(rank_by_sales(wash_rows(raw_rows)))
    velocity.apply(products)
    hint = ReleaseHint("delisted", products[0].product_id, products[0].sku, "NJ",
                       locked=480, suggested_release=480, sales_rank=1)
    path = write_workbook(
        tmp_path / "decisions.xlsx",
        products,
        warehouse_names(products),
        [],
        {"Generated": "test"},
        hints=[hint],
    )
    book = openpyxl.load_workbook(path)
    sheet = book["提示"]
    assert sheet.cell(2, 1).value == "疑似下架"
    from pfa_tools.tools.restock.products import item_code
    assert sheet.cell(2, 2).value == item_code(products[0].sku)

    top = book["Top Sellers"]
    headers = [c.value for c in top[1]]
    assert "销售状态" in headers and "需求依据" in headers
    status_col = headers.index("销售状态") + 1
    assert top.cell(3, status_col).value in {"正常", "疑似下架", "动销变慢", "新品/放量"}



def test_actions_show_huohao_and_keep_the_retail_sku(tmp_path, raw_rows):
    from pfa_tools.tools.restock.models import Decision

    products = rank_by_sales(wash_rows(raw_rows))
    d = Decision(sku="24051-B", product_id=products[0].product_id, action="LOCK_STOCK",
                 from_warehouse="NJ(Ethel)", to_warehouse="NJ", source_pool="on-hand", quantity=24)
    path = write_workbook(tmp_path / "d.xlsx", products, warehouse_names(products), [d],
                          {"Generated": "test"}, codes={"24051-B": "24051-12"})
    sheet = openpyxl.load_workbook(path)["Actions"]
    headers = [c.value for c in sheet[1]]
    assert sheet.cell(2, headers.index("货号") + 1).value == "24051-12"
    assert sheet.cell(2, headers.index("电商 SKU") + 1).value == "24051-B"


def test_display_code_is_the_bare_huohao():
    from pfa_tools.tools.restock.products import display_code
    codes = {"24051-B": "24051-12"}
    assert display_code("24050-12-A") == "24050-12"
    assert display_code("60393-4-COLOR_MIXING") == "60393"
    assert display_code("24051-B", codes) == "24051-12"
    assert display_code("OL60395（4 口味，按 B_Y 计）") == "OL60395"
    assert display_code("OL60423（4 口味）") == "OL60423"
