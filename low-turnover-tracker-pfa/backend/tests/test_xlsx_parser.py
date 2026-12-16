from app.services.xlsx_parser import get_tracked_skus, parse_xlsx


def test_parse_xlsx_reads_sku_and_origin(mini_xlsx):
    records = parse_xlsx(mini_xlsx)
    assert len(records) == 3
    by_sku = {r.sku: r for r in records}
    assert set(by_sku) == {"48261", "ZY-NEON-REG", "50001"}
    assert by_sku["48261"].origin_country == "越南"
    assert by_sku["50001"].origin_country == "中国"
    # numeric SKU coerced to a stripped string
    assert isinstance(by_sku["50001"].sku, str)


def test_parse_xlsx_ignores_xlsx_stock_and_cost(mini_xlsx):
    # The xlsx's stock/cost columns are never trusted — records carry no stock.
    rec = next(r for r in parse_xlsx(mini_xlsx) if r.sku == "48261")
    assert not hasattr(rec, "us_stock") or rec.us_stock is None


def test_get_tracked_skus_returns_plain_list(mini_xlsx):
    skus = get_tracked_skus(mini_xlsx)
    assert skus == ["48261", "ZY-NEON-REG", "50001"]


from pathlib import Path

import pytest

from app.config import XLSX_PATH
from app.services.xlsx_parser import map_images_to_skus


@pytest.mark.skipif(not XLSX_PATH.exists(), reason="source.xlsx not present")
def test_live_roster_and_images(tmp_path):
    skus = get_tracked_skus(XLSX_PATH)
    # source.xlsx has 542 data rows (2..543) but SKUs 50540 (rows 14-15) and
    # 36336 (rows 304, 328) are each duplicated with identical data, so the
    # deduped roster is 540 unique SKUs. Product.sku is unique -> 540 is correct.
    assert len(skus) == 540
    assert len(set(skus)) == len(skus)
    assert "48261" in skus and "ZY-TL-WQ-15TR" in skus
    images = map_images_to_skus(XLSX_PATH, tmp_path)
    assert len(images) >= 500          # ~540 embedded
    for name in list(images.values())[:5]:
        assert (tmp_path / name).stat().st_size > 0
