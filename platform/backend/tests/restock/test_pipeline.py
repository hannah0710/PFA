"""One run end to end, on real rows, under different settings."""

from pathlib import Path

from pfa_tools.tools.restock import pipeline
from pfa_tools.tools.restock.settings import Settings

FIXTURES = Path(__file__).parent / "fixtures"


def raw(raw_rows, tmp_path):
    return pipeline.RawData(
        raw_dir=tmp_path / "2026-10-07" / "raw", rows=raw_rows, total=len(raw_rows),
        filter={}, source="test", arrivals={}, master=None, orders=None,
    )


def count(result, action):
    return sum(1 for d in result.decisions if d.action == action)


def test_default_settings_produce_decisions(raw_rows, tmp_path):
    result = pipeline.compute(raw(raw_rows, tmp_path))
    assert result.decisions
    assert any("raw/products.json" in n for n in result.notes)
    assert any("raw/orders.json" in n for n in result.notes)


def test_a_shorter_lock_target_locks_less(raw_rows, tmp_path):
    base = pipeline.compute(raw(raw_rows, tmp_path))
    short = pipeline.compute(raw(raw_rows, tmp_path), Settings(lock_cover_days=30))
    assert count(short, "LOCK_STOCK") < count(base, "LOCK_STOCK")


def test_a_longer_retail_target_transfers_more(raw_rows, tmp_path):
    base = pipeline.compute(raw(raw_rows, tmp_path))
    long = pipeline.compute(raw(raw_rows, tmp_path), Settings(heller_cover_days=30, ca_cover_days=30))
    assert count(long, "REPLENISH_RETAIL") > count(base, "REPLENISH_RETAIL")


def test_the_demand_split_reaches_every_rule(raw_rows, tmp_path):
    rules = pipeline.build_rules(Settings(nj_share=0.6))
    assert {r.demand_share for r in rules.regions} == {0.6, 0.4}
    assert {t.demand_share for t in rules.retail.targets} == {0.6, 0.4}
    assert rules.release.retail_rule is rules.retail
    assert rules.cross.lock_rule is rules.lock


def test_expected_locks_at_one_warehouse_become_one_row():
    from pfa_tools.tools.restock.models import Decision

    on_time = Decision(sku="T", product_id="p", action="LOCK_STOCK", from_warehouse="NJ(Ethel)",
                       to_warehouse="NJ", source_pool="expected", quantity=96, quantity_cases=2,
                       priority="P1", reason="r", details={"source_available": 96})
    late = Decision(sku="T", product_id="p", action="LOCK_STOCK", from_warehouse="NJ(Ethel)",
                    to_warehouse="NJ", source_pool="expected-late", quantity=1296, quantity_cases=27,
                    priority="P1", reason="r", listing_risk=True, arrival_date="2026-10-27",
                    details={"source_available": 1296, "stockout_gap_days": 6.0, "arrival_days": 19})
    on_hand = on_time.model_copy(update={"source_pool": "on-hand", "quantity": 48, "quantity_cases": 1})
    merged = pipeline.merge_expected_locks([on_time, on_hand, late])
    assert [(d.source_pool, d.quantity_cases) for d in merged] == [("expected", 29), ("on-hand", 1)]
    row = merged[0]
    assert row.listing_risk and row.arrival_date == "2026-10-27"
    assert "其中晚到 1,296 件" in row.reason
    assert row.details["stockout_gap_days"] == 6.0


def test_unreliable_shipments_leave_expected_stock_and_raise_a_hint(raw_rows, tmp_path):
    from pfa_tools.tools.restock.rules.release import HINT_EXPECTED
    from pfa_tools.tools.restock.wash import wash_rows

    product = next(p for p in wash_rows(raw_rows) if any(
        s.wholesale_expected > 0 for s in p.warehouses.values()))
    warehouse = next(w for w, s in product.warehouses.items() if s.wholesale_expected > 0)
    expected = product.warehouses[warehouse].wholesale_expected
    data = raw(raw_rows, tmp_path)
    data.arrivals = {f"{product.product_id}|{warehouse}": [{
        "quantityExpected": expected, "quantityLock": 0, "transportOrderStatus": 25,
        "transportOrderStatusName": "Receiveing", "transportOrderNumber": "CQTEST",
        "deliveryDate": "2026-01-01T00:00:00.000+08:00"}]}
    result = pipeline.compute(data)
    hints = [h for h in result.hints if h.kind == HINT_EXPECTED]
    assert [h.shipments[0][0] for h in hints] == ["CQTEST"]
    stock = next(p for p in result.ranked if p.product_id == product.product_id).warehouses[warehouse]
    assert stock.wholesale_expected == 0 and stock.wholesale_expected_unreliable == expected
