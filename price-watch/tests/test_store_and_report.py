import json
from pathlib import Path

from openpyxl import load_workbook

from price_watch import store
from price_watch.diff import diff_runs
from price_watch.report import write_report
from price_watch.sources import Snapshot, parse_rows

FIXTURE = Path(__file__).parent / "fixtures" / "product_paged.json"


def snapshot(mutate=None):
    rows = json.loads(FIXTURE.read_text())["rows"]
    if mutate:
        mutate(rows)
    products, prices, duplicates = parse_rows(rows)
    return Snapshot("test", {"enabled": True}, rows, products, prices, duplicates)


def test_roundtrip_and_watched_price_is_wholesale_case(tmp_path):
    conn = store.connect(tmp_path / "prices.db")
    run_id = store.save_snapshot(conn, snapshot(), "2026-10-07 09:00:00")

    watched = store.load_watched(conn, run_id)
    assert watched["61320"].price == 0.75
    assert watched["89249"].price == 2.05
    assert watched["89249"].operator_id == "op-a"
    assert watched["NOPRICE"].price is None
    assert store.get_run(conn, run_id).product_count == 3

    # All three tiers are archived even though only one is watched.
    assert {(r["tier"], r["case_price"]) for r in store.sku_history(conn, "61320")} == {
        (1, 0.85), (2, 0.75), (3, 0.72)
    }


def test_runs_resolve_by_id_and_by_date(tmp_path):
    conn = store.connect(tmp_path / "prices.db")
    first = store.save_snapshot(conn, snapshot(), "2026-10-07 09:00:00")
    second = store.save_snapshot(conn, snapshot(), "2026-10-07 17:00:00")
    third = store.save_snapshot(conn, snapshot(), "2026-10-14 09:00:00")

    assert store.resolve_run(conn, str(first)).run_id == first
    assert store.resolve_run(conn, "2026-10-07").run_id == second  # that day's last
    assert store.resolve_run(conn, "2026-10-14").run_id == third
    assert store.resolve_run(conn, "2026-11-01") is None
    assert store.previous_run(conn, third).run_id == second
    assert store.previous_run(conn, first) is None


def test_end_to_end_diff_lands_in_the_workbook(tmp_path):
    conn = store.connect(tmp_path / "prices.db")
    old_id = store.save_snapshot(conn, snapshot(), "2026-10-07 09:00:00")

    def reprice(rows):
        for price in rows[1]["prices"]:
            if price["customerCategoryType"] == 2:
                price["casePrice"] = 2.25      # wholesale: reported
            if price["customerCategoryType"] == 1:
                price["casePrice"] = 9.99      # retail: archived, not reported

    new_id = store.save_snapshot(conn, snapshot(reprice), "2026-10-14 09:00:00")
    store.save_operators(conn, {"op-a": "Alice"})

    diff = diff_runs(store.load_watched(conn, old_id), store.load_watched(conn, new_id))
    assert [c.sku.sku for c in diff.changed] == ["89249"]

    path = write_report(
        tmp_path / "out.xlsx", store.get_run(conn, new_id), store.get_run(conn, old_id),
        diff, store.operator_names(conn),
    )
    wb = load_workbook(path)
    assert wb.sheetnames == ["批发价变动", "新设或清空", "新增或下架SKU", "说明"]
    rows = list(wb["批发价变动"].iter_rows(values_only=True))
    assert rows[1][0] == "89249"
    assert rows[1][4:7] == (2.05, 2.25, 0.2)
    assert rows[1][9] == "Alice"


def test_baseline_report_has_no_diff_sheets(tmp_path):
    conn = store.connect(tmp_path / "prices.db")
    run_id = store.save_snapshot(conn, snapshot(), "2026-10-07 09:00:00")
    watched = store.load_watched(conn, run_id)
    path = write_report(
        tmp_path / "out.xlsx", store.get_run(conn, run_id), None, None, {},
        recent=[watched["89249"]],
    )
    wb = load_workbook(path)
    assert wb.sheetnames == ["近30天改过价", "说明"]
    assert list(wb["近30天改过价"].iter_rows(values_only=True))[1][0] == "89249"
