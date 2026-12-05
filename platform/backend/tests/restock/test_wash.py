"""Wash correctness, anchored on real rows and on the Excel export they match."""

import copy

from pfa_tools.tools.restock.wash import (
    thumbnail_url,
    warehouse_names,
    wash_row,
    wash_rows,
    wash_warehouse,
)


def test_discovers_warehouses_without_hardcoding(raw_rows):
    products = wash_rows(raw_rows)
    assert set(warehouse_names(products)) == {
        "NJ(Ethel)",
        "NJ(Heller)",
        "CA",
        "CAD",
    }


def test_totals_come_from_warehouses_not_row_level(raw_row_by_sku):
    """The row-level field lies; the per-warehouse array doesn't.

    On RE89212-A the API reports row-level quantityWholesaleLockedExpected = 0
    while its warehouses hold 12,720 at NJ(Ethel) and 16,824 at CA. The Excel
    export agrees with the warehouses, so any total has to be derived from
    `sums`.
    """
    raw = raw_row_by_sku["RE89212-A"]
    assert raw["quantityWholesaleLockedExpected"] == 0

    product = wash_row(raw)
    assert product.warehouses["NJ(Ethel)"].wholesale_locked_expected == 12720
    assert product.warehouses["CA"].wholesale_locked_expected == 16824
    assert product.total_locked > 0


def test_retail_saleable_matches_the_export(raw_row_by_sku):
    product = wash_row(raw_row_by_sku["RE89212-A"])
    by_warehouse = {
        name: stock.retail_saleable
        for name, stock in product.warehouses.items()
        if stock.retail_saleable
    }
    assert by_warehouse == {"NJ(Heller)": 4886, "CA": 834}
    assert product.total_retail_saleable == 5720


def test_pending_locks_are_kept_separate(raw_row_by_sku):
    """The wait-audit numbers the Excel export omits.

    The portal's `quantityOwnOrderLock` already *includes* the wait-audit lock:
    at NJ(Heller) it reads 4,650 with 2,400 wait-audit, and the portal's own
    total (`replaceProductStocks[].quantityOrderLock`) is 4,650, not 7,050.
    So approved is 2,250, and approved + pending is the portal's total.
    """
    raw = raw_row_by_sku["89991-8-COLOR_MIXING"]
    raw_heller = next(s for s in raw["sums"] if s["warehouseName"] == "NJ(Heller)")
    portal_total = sum(x["quantityOrderLock"] for x in raw_heller["replaceProductStocks"])

    product = wash_row(raw)
    heller = product.warehouses["NJ(Heller)"]
    assert heller.wholesale_locked_local_pending == 2400
    assert heller.wholesale_locked_local == 4650 - 2400
    assert heller.locked_local_incl_pending == portal_total == 4650
    assert product.total_locked_incl_pending == product.total_locked + 2400


def test_wait_audit_lock_is_never_counted_twice():
    """Wait-audit locks sit inside the approved-plus-pending figure the portal
    reports, for every lock kind; approved is what's left, never below 0."""
    entry = {
        "warehouseName": "NJ(Heller)",
        "quantityOwnOrderLock": 2400,
        "quantityOwnWaitAuditOrderLock": 2400,
        "quantityTransferOrderLock": 500,
        "quantityTransferWaitAuditOrderLock": 200,
        "quantityWholesaleLockedExpected": 100,
        "quantityWholesaleWaitAuditLockedExpected": 300,
    }
    stock = wash_warehouse(entry, set())
    assert (stock.wholesale_locked_local, stock.wholesale_locked_local_pending) == (0, 2400)
    assert (stock.wholesale_locked_transfer, stock.wholesale_locked_transfer_pending) == (300, 200)
    # Pending above the reported figure: approved floors at 0, pending kept.
    assert (stock.wholesale_locked_expected, stock.wholesale_locked_expected_pending) == (0, 300)
    assert stock.locked_local_incl_pending == 2400


def test_soldout_warehouse_is_recorded(raw_row_by_sku):
    product = wash_row(raw_row_by_sku["30166-A"])
    assert product.soldout_warehouses == {"CA"}
    assert product.warehouses["CA"].is_soldout is True
    assert product.warehouses["NJ(Heller)"].is_soldout is False


def test_soldout_warehouse_absent_from_sums_still_appears(raw_row_by_sku):
    """Otherwise "sold out everywhere" would read as "sold out nowhere"."""
    raw = copy.deepcopy(raw_row_by_sku["30166-A"])
    raw["sums"] = [s for s in raw["sums"] if s["warehouseName"] != "CA"]

    product = wash_row(raw)
    assert "CA" in product.warehouses
    assert product.warehouses["CA"].is_soldout is True
    assert product.warehouses["CA"].retail_saleable == 0


def test_row_with_no_stock_anywhere(raw_row_by_sku):
    raw = copy.deepcopy(raw_row_by_sku["RE89212-A"])
    raw["sums"] = []

    product = wash_row(raw)
    assert product.warehouses == {}
    assert product.total_retail_saleable == 0
    assert product.total_locked == 0


def test_days_cover_is_none_when_nothing_sells(raw_row_by_sku):
    """The API answers non-sellers with sentinels (16,817 days, a 2035 date);
    those must never reach a decision as if they were real."""
    raw = copy.deepcopy(raw_row_by_sku["RE89212-A"])
    raw["quantitySaleAveragePast7"] = 0
    raw["quantitySaleAveragePast30"] = 0
    raw["estimatedStockoutDays_Past7"] = 16817

    product = wash_row(raw)
    assert product.days_cover_7d is None
    assert product.days_cover_30d is None
    assert "estimatedStockoutDays_Past7" not in product.raw


def test_duplicate_sku_is_flagged_not_dropped(raw_rows):
    """The report can carry one SKU twice with different case specs."""
    duplicated = list(raw_rows) + [copy.deepcopy(raw_rows[0])]
    duplicated[-1]["productId"] = "second-row-same-sku"

    products = wash_rows(duplicated)
    same_sku = [p for p in products if p.sku == raw_rows[0]["productNumber"]]
    assert len(same_sku) == 2
    assert all(p.duplicate_sku for p in same_sku)
    assert not any(
        p.duplicate_sku for p in products if p.sku != raw_rows[0]["productNumber"]
    )


def test_unmapped_fields_are_preserved(raw_row_by_sku):
    product = wash_row(raw_row_by_sku["RE89212-A"])
    assert "corpId" in product.raw
    assert "sums" not in product.raw


def test_wholesale_product_id_is_kept_for_the_master_join(raw_row_by_sku):
    row = raw_row_by_sku["RE89212-A"]
    assert wash_row(row).wholesale_product_id == row["wholesaleProductId"]


def test_thumbnail_url_rewrites_the_size_suffix():
    assert (
        thumbnail_url("/images/stores/703/66/4718312317220578356.jpg!2000x2000")
        == "https://res.pfa.com/images/stores/703/66/4718312317220578356.webp!200x200"
    )
    assert thumbnail_url("") is None


def test_negative_expected_is_washed_to_zero_and_remembered():
    """60118-A at CA: -312 unlocked expected against 552 locked."""
    from pfa_tools.tools.restock.wash import wash_warehouse

    stock = wash_warehouse(
        {"warehouseName": "CA", "quantityWholesaleExpected": -312,
         "quantityWholesaleLockedExpected": 552, "quantityWholesaleAvaialble": 144},
        set(),
    )
    assert stock.wholesale_expected == 0
    assert stock.wholesale_expected_overlocked == 312
    assert stock.wholesale_locked_expected == 552
