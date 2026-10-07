import json
from pathlib import Path

from price_watch.config import TIER_IMPORT, TIER_RETAIL, TIER_WHOLESALE
from price_watch.sources import parse_rows

ROWS = json.loads((Path(__file__).parent / "fixtures" / "product_paged.json").read_text())["rows"]


def _case_prices(prices, sku):
    return {p.tier: p.case_price for p in prices if p.sku == sku}


def test_tiers_are_read_by_category_not_position():
    _, prices, _ = parse_rows(ROWS)
    # The two products list their tiers in different orders.
    assert _case_prices(prices, "61320") == {TIER_RETAIL: 0.85, TIER_WHOLESALE: 0.75, TIER_IMPORT: 0.72}
    assert _case_prices(prices, "89249") == {TIER_RETAIL: 2.5, TIER_WHOLESALE: 2.05, TIER_IMPORT: 1.95}


def test_product_without_prices_is_kept():
    products, prices, _ = parse_rows(ROWS)
    assert "NOPRICE" in [p.sku for p in products]
    assert _case_prices(prices, "NOPRICE") == {}


def test_duplicate_sku_keeps_first_row_and_is_reported():
    products, prices, duplicates = parse_rows(ROWS)
    assert duplicates == ["61320"]
    assert [p.sku for p in products].count("61320") == 1
    assert _case_prices(prices, "61320")[TIER_WHOLESALE] == 0.75


def test_english_names_preferred_with_chinese_fallback():
    products, _, _ = parse_rows(ROWS)
    by_sku = {p.sku: p for p in products}
    assert by_sku["61320"].category == "Perfume"
    assert by_sku["NOPRICE"].category == "其他"
