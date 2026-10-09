"""Bundles sized in singles; flavour families sized through each flavour."""

from pfa_tools.tools.restock import units
from pfa_tools.tools.restock.models import Decision, ProductRow, WarehouseStock
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.retail_cover import RetailCoverRule

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]


def product(sku, pid, avg7=100.0, wid="", case_pack=40.0, **per_warehouse):
    warehouses = {n: WarehouseStock(warehouse_id=n, warehouse_name=n) for n in WAREHOUSES}
    for name, buckets in per_warehouse.items():
        for f, q in buckets.items():
            setattr(warehouses[name], f, float(q))
    return ProductRow(
        product_id=pid, sku=sku, case_pack=case_pack, avg_daily_7d=avg7,
        sales_past_7d=avg7 * 7, warehouses=warehouses, wholesale_product_id=wid,
    )


def test_bundle_size_is_read_from_the_sku():
    assert units.bundle_size("60393-4-COLOR_MIXING") == 4
    assert units.bundle_size("89984-6COLOR_MIX") == 6
    assert units.bundle_size("89990-8-COLOR_MIXED") == 8
    assert units.bundle_size("60396-VIOLET_ORCHID") == 1


def test_a_bundle_is_sized_in_singles():
    """10/day bundles of 4, CA: 30% x 40 singles = 12/day x 10 days = 120
    singles needed, against 10 bundles (40 singles) on hand → short 80."""
    p = product("60393-4-COLOR_MIXING", "b", avg7=10, case_pack=24,
                CA={"retail_saleable": 10, "wholesale_locked_local": 100})
    [scaled], _ = units.for_rules([p])
    assert scaled.demand_daily == 40
    ca = next(a for a in RetailCoverRule().assess(scaled, RuleContext(warehouses=WAREHOUSES))
              if a.warehouse == "CA")
    assert ca.shortfall == 80
    assert p.avg_daily_7d == 10  # the displayed row is untouched


SHARED = {"wholesale_locked_local": 4000, "wholesale_saleable": 9000}


def family():
    """60396 in 4 flavours, a case of 40 = 10 of each."""
    return [
        product("60396-SWEET_GUAVA", "f1", avg7=30, wid="w", CA={"retail_saleable": 600, **SHARED}),
        product("60396-BLACK_PLUM", "f2", avg7=30, wid="w", CA={"retail_saleable": 700, **SHARED}),
        product("60396-VIOLET_ORCHID", "f3", avg7=20, wid="w", CA={"retail_saleable": 10, **SHARED}),
        product("60396-CUCUMBER_MELON", "f4", avg7=25, wid="w", CA={"retail_saleable": 70, **SHARED}),
    ]


def test_flavours_sharing_a_wholesale_product_are_one_family():
    fams = units.families(family())
    assert {f.k for f in fams.values()} == {4}
    assert next(iter(fams.values())).base == "60396"


def test_a_flavour_sees_its_own_stock_times_k_and_the_shared_pool_once():
    scaled, _ = units.for_rules(family())
    violet = scaled[2]
    assert violet.warehouses["CA"].retail_saleable == 40
    assert violet.warehouses["CA"].wholesale_locked_local == 4000
    assert violet.demand_daily == 80


def test_the_family_gap_is_k_times_the_worst_flavours_gap():
    """VIOLET_ORCHID at CA: 30% x 20 = 6/day x 10 days = 60, has 10 → short 50
    of that flavour → 50 x 4 = 200 pcs of 60396 = 5 cases."""
    scaled, fams = units.for_rules(family())
    ctx = RuleContext(warehouses=WAREHOUSES)
    decisions = [d for p in scaled for d in (RetailCoverRule().evaluate(p, ctx) or [])]
    kept = units.collapse(decisions, fams)
    ca = [d for d in kept if d.to_warehouse == "CA"]
    assert [(d.quantity_cases, d.sku) for d in ca] == [(5, "60396（4 口味，按 VIOLET_ORCHID 计）")]


def test_a_family_release_needs_every_flavour_to_spare_it():
    fams = units.families(family())
    d = lambda pid, q: Decision(sku=pid, product_id=pid, action="RELEASE_LOCK",
                                quantity=q, quantity_cases=int(q // 40), to_warehouse="CA")
    assert units.collapse([d("f1", 400), d("f2", 800), d("f3", 120)], fams) == []
    kept = units.collapse([d("f1", 400), d("f2", 800), d("f3", 120), d("f4", 200)], fams)
    assert [x.quantity for x in kept] == [120]


def test_unrelated_products_pass_through():
    p = product("12345-A", "x", wid="solo")
    scaled, fams = units.for_rules([p])
    assert scaled == [p] and fams == {}
