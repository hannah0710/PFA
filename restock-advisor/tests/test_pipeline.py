"""One run end to end, on real rows, under different settings."""

from pathlib import Path

from restock_advisor import pipeline
from restock_advisor.settings import Settings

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
