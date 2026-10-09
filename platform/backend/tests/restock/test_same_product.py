"""Interchangeable SKUs judged as one product, executed as real SKUs."""

from pfa_tools.tools.restock import same_product
from pfa_tools.tools.restock.models import Decision, ProductRow, WarehouseStock
from pfa_tools.tools.restock.rules.lock_cover import Arrival

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]


def product(sku, pid, avg7, case_pack=24.0, **per_warehouse):
    warehouses = {
        n: WarehouseStock(warehouse_id=f"id-{n}", warehouse_name=n) for n in WAREHOUSES
    }
    for name, buckets in per_warehouse.items():
        for field, qty in buckets.items():
            setattr(warehouses[name], field, float(qty))
    return ProductRow(
        product_id=pid, sku=sku, name=sku, case_pack=case_pack,
        avg_daily_7d=avg7, sales_past_7d=avg7 * 7, warehouses=warehouses,
    )


def pair(**kw):
    re = product("RE89212-A", "p-re", 482, CA={"retail_saleable": 613, "wholesale_locked_local": 10608})
    base = product("89212-A", "p-base", 73, CA={"retail_saleable": 2093, "wholesale_locked_local": 33816})
    other = product("OTHER-1", "p-x", 10)
    return re, base, other


def test_the_pair_becomes_one_row_with_summed_sales_and_stock():
    re, base, other = pair()
    products, members_of, problems = same_product.merge([re, base, other])
    assert problems == []
    assert [p.sku for p in products] == ["OTHER-1", "RE89212-A + 89212-A"]
    merged = products[1]
    assert merged.avg_daily_7d == 555
    assert merged.warehouses["CA"].retail_saleable == 613 + 2093
    assert merged.warehouses["CA"].wholesale_locked_local == 10608 + 33816
    assert [m.sku for m in members_of[merged.product_id]] == ["RE89212-A", "89212-A"]


def test_members_are_left_untouched():
    re, base, _ = pair()
    same_product.merge([re, base])
    assert re.warehouses["CA"].retail_saleable == 613


def test_one_member_alone_is_not_merged():
    re, _, other = pair()
    products, members_of, _ = same_product.merge([re, other])
    assert [p.sku for p in products] == ["RE89212-A", "OTHER-1"]
    assert members_of == {}


def test_different_case_packs_are_not_merged():
    re = product("RE89212-A", "p-re", 482, case_pack=24)
    base = product("89212-A", "p-base", 73, case_pack=12)
    products, members_of, problems = same_product.merge([re, base])
    assert members_of == {}
    assert "case packs differ" in problems[0]


def test_arrivals_are_pooled_under_the_merged_id():
    re, base, _ = pair()
    _, members_of, _ = same_product.merge([re, base])
    gid = next(iter(members_of))
    a1, a2 = Arrival(quantity=100, days_until_delivery=5), Arrival(quantity=200, days_until_delivery=9)
    merged = same_product.merge_arrivals({"p-re|CA": [a1], "p-base|CA": [a2]}, members_of)
    assert merged[f"{gid}|CA"] == [a1, a2]


def test_decisions_go_back_to_the_sku_holding_the_pool_most_first():
    re, base, _ = pair()
    _, members_of, _ = same_product.merge([re, base])
    gid = next(iter(members_of))
    # 1,500 cases of locked CA stock to move: 89212-A holds 1,409 cases,
    # RE89212-A 442 — the bigger pool goes first.
    d = Decision(
        sku="RE89212-A + 89212-A", product_id=gid, action="REPLENISH_RETAIL",
        quantity=36000, quantity_cases=1500, from_warehouse="CA", to_warehouse="CA",
        reason="CA short",
    )
    pieces = same_product.split_decisions([d], members_of, lambda _: "P1")
    assert [(p.sku, p.quantity_cases) for p in pieces] == [("89212-A", 1409), ("RE89212-A", 91)]
    assert all(p.priority == "P1" and p.product_id == gid for p in pieces)
    assert pieces[0].details["source_available"] == 33816
    assert "same product as RE89212-A" in pieces[0].reason


def test_other_products_pass_through_unchanged():
    d = Decision(sku="OTHER-1", product_id="p-x", action="LOCK_STOCK", quantity=24, quantity_cases=1)
    assert same_product.split_decisions([d], {}, lambda _: "P2") == [d]


def test_member_lookup_targets_fan_out_to_members_with_expected_stock():
    re = product("RE89212-A", "p-re", 482, **{"NJ(Ethel)": {"wholesale_expected": 2712}})
    base = product("89212-A", "p-base", 73, **{"NJ(Ethel)": {"wholesale_expected": 90840}}, CA={"wholesale_expected": 9960})
    _, members_of, _ = same_product.merge([re, base])
    gid = next(iter(members_of))
    targets = same_product.member_lookup_targets({(gid, "NJ(Ethel)"), (gid, "CA"), ("p-x", "CA")}, members_of)
    assert targets == {("p-re", "NJ(Ethel)"), ("p-base", "NJ(Ethel)"), ("p-base", "CA"), ("p-x", "CA")}


def test_region_totals_are_summed_under_the_merged_id():
    re, base, _ = pair()
    _, members_of, _ = same_product.merge([re, base])
    gid = next(iter(members_of))
    totals = same_product.merge_region_totals({"p-re|NJ": 120, "p-base|NJ": 48, "p-x|CA": 5}, members_of)
    assert totals[f"{gid}|NJ"] == 168
    assert totals["p-x|CA"] == 5
