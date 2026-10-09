"""Playbook rule 4 — cross-region transfer.

100/day split NJ 70 / CA 30; 24 a case. India/Turkey go 美东调美西 (keep 120
days at NJ, fill CA to 90); China goes 美西调美东 (keep 60 at CA, fill NJ to 60).
"""

from pfa_tools.tools.restock.models import ProductRow, WarehouseStock
from pfa_tools.tools.restock.rules.base import RuleContext
from pfa_tools.tools.restock.rules.cross_region import CrossRegionRule, lane_for

WAREHOUSES = ["NJ(Ethel)", "NJ(Heller)", "CA", "CAD"]
ALIASES = {"ethel": "NJ(Ethel)", "heller": "NJ(Heller)", "ca": "CA"}


def make_product(origin="India", **per_warehouse):
    warehouses = {
        name: WarehouseStock(warehouse_id=f"id-{name}", warehouse_name=name)
        for name in WAREHOUSES
    }
    for alias, buckets in per_warehouse.items():
        for field, qty in buckets.items():
            setattr(warehouses[ALIASES[alias]], field, float(qty))
    return ProductRow(
        product_id="p1", sku="TEST-1", case_pack=24.0, avg_daily_7d=100.0,
        sales_past_7d=700, warehouses=warehouses, origin=origin,
    )


def evaluate(product, rank=1):
    context = RuleContext(warehouses=WAREHOUSES, ranks={product.product_id: rank})
    return CrossRegionRule().evaluate(product, context) or []


#: NJ well stocked — 70/day x 120 = 8,400 kept; locks at Ethel are the
#: first thing shipped. Heller retail covers R1 so it doesn't draw on them.
NJ_FLUSH = {
    "heller": {"retail_saleable": 2000},
    "ethel": {"wholesale_locked_local": 20_000},
}


def test_india_goes_east_to_west_and_fills_ca_to_90_days():
    """CA has 300 (10 days of 30/day) and nothing lockable. Need 90 x 30 − 300
    = 2,400 = 100 cases; NJ surplus 22,000 − 8,400 is plenty."""
    rows = evaluate(make_product(ca={"retail_saleable": 300}, **NJ_FLUSH))
    assert [(d.from_warehouse, d.to_warehouse, d.quantity_cases) for d in rows] == [
        ("NJ(Ethel)", "CA", 100)
    ]
    assert rows[0].source_pool == "locked-local"
    assert rows[0].priority == "P0"  # 10 days < 14


def test_turkey_takes_the_same_lane():
    assert lane_for(make_product(origin="Turkey")).label == "美东调美西"
    assert lane_for(make_product(origin="印度")).label == "美东调美西"


def test_china_goes_west_to_east():
    """NJ has 700 (10 days of 70/day). Fill to 60 x 70 − 700 = 3,500; CA keeps
    60 x 30 = 1,800 of its 10,000."""
    product = make_product(
        origin="China",
        heller={"retail_saleable": 700},
        ca={"retail_saleable": 1000, "wholesale_locked_local": 9000},
    )
    rows = evaluate(product)
    assert {(d.from_warehouse, d.to_warehouse) for d in rows} == {("CA", "NJ")}
    assert sum(d.quantity for d in rows) == 3480  # 145 cases, rounded down


def test_other_origins_never_cross():
    assert evaluate(make_product(origin="Vietnam", ca={"retail_saleable": 0}, **NJ_FLUSH)) == []
    assert evaluate(make_product(origin="", ca={"retail_saleable": 0}, **NJ_FLUSH)) == []


def test_only_the_top_200_sellers_qualify():
    product = make_product(ca={"retail_saleable": 300}, **NJ_FLUSH)
    assert evaluate(product, rank=200)
    assert evaluate(product, rank=201) == []


def test_dest_with_a_month_of_cover_is_left_alone():
    assert evaluate(make_product(ca={"retail_saleable": 900}, **NJ_FLUSH)) == []


def test_dest_with_lockable_stock_is_left_to_r2():
    product = make_product(ca={"retail_saleable": 300, "wholesale_saleable": 24}, **NJ_FLUSH)
    assert evaluate(product) == []


def test_source_without_surplus_sends_nothing():
    """NJ 8,000 < 120 x 70."""
    product = make_product(
        ca={"retail_saleable": 300},
        heller={"retail_saleable": 2000},
        ethel={"wholesale_locked_local": 6000},
    )
    assert evaluate(product) == []


def test_move_is_capped_by_the_source_surplus():
    """NJ 9,000 − 8,400 = 600 surplus = 25 cases, though CA wants 100."""
    product = make_product(
        ca={"retail_saleable": 300},
        heller={"retail_saleable": 2000},
        ethel={"wholesale_locked_local": 7000},
    )
    assert sum(d.quantity_cases for d in evaluate(product)) == 25


def test_wholesale_saleable_counts_toward_the_source_and_ships_after_locks():
    product = make_product(
        ca={"retail_saleable": 300},
        heller={"retail_saleable": 2000},
        ethel={"wholesale_locked_local": 480, "wholesale_saleable": 20_000},
    )
    rows = evaluate(product)
    assert [(d.source_pool, d.quantity_cases) for d in rows] == [
        ("locked-local", 20),
        ("wholesale-saleable", 80),
    ]


def test_a_delisted_product_moves_nothing():
    from pfa_tools.tools.restock.models import Velocity

    product = make_product(ca={"retail_saleable": 0}, **NJ_FLUSH)
    product.velocity = Velocity(status="delisted", demand_daily=0)
    assert evaluate(product) == []
