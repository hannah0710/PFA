"""Item + region set to clearance → no system suggestions there."""

from dataclasses import dataclass

from pfa_tools.tools.restock.clearance import NOTE, Clearance, regions
from pfa_tools.tools.restock.models import Decision, ProductRow


def _p(pid, sku, soldout=()):
    return ProductRow(product_id=pid, sku=sku, soldout_warehouses=set(soldout))


def _d(sku, action, to, pid="p1", source="系统", note=""):
    return Decision(sku=sku, product_id=pid, action=action, quantity=24, to_warehouse=to, source=source, note=note)


def test_regions_group_nj_warehouses():
    assert regions({"CA"}) == {"CA"}
    assert regions({"NJ(Ethel)"}) == {"NJ"}
    assert regions({"NJ(Heller)", "NJ(Ethel)", "CA"}) == {"NJ", "CA"}
    assert regions(()) == set()


def test_system_decisions_dropped_only_in_the_clearance_region():
    a = _p("p1", "A-1", {"CA"})
    c = Clearance.of([a], [a])
    kept, dropped = c.drop([
        _d("A-1", "REPLENISH_RETAIL", "CA"),
        _d("A-1", "LOCK_STOCK", "CA"),
        _d("A-1", "RELEASE_LOCK", "CA"),
        _d("A-1", "CROSS_REGION_TRANSFER", "CA"),
        _d("A-1", "REPLENISH_RETAIL", "NJ(Heller)"),
        _d("A-1", "LOCK_STOCK", "NJ"),
    ])
    assert dropped == 4
    assert [(d.action, d.to_warehouse) for d in kept] == [("REPLENISH_RETAIL", "NJ(Heller)"), ("LOCK_STOCK", "NJ")]


def test_external_requests_are_kept_with_a_note():
    a = _p("p1", "A-1", {"NJ(Heller)", "NJ(Ethel)"})
    c = Clearance.of([a], [a])
    kept, dropped = c.drop([
        _d("A-1", "LOCK_STOCK", "NJ", source="外部"),
        _d("A-1", "RETURN_TO_WHOLESALE", "NJ(Heller)", source="外部修改", note="系统建议 24 件 → 外部需求 48 件"),
    ])
    assert dropped == 0
    assert [d.note for d in kept] == [NOTE, f"系统建议 24 件 → 外部需求 48 件；{NOTE}"]
    again, _ = c.drop(kept)
    assert [d.note for d in again] == [d.note for d in kept]


def test_same_product_members_use_their_own_flag():
    # Merged row: clearance only where every member is (here: nowhere).
    a, b = _p("p1", "A-RED", {"CA"}), _p("p2", "A-BLUE")
    merged = _p("p1", "A-RED")
    c = Clearance.of([a, b], [merged])
    kept, dropped = c.drop([_d("A-RED", "LOCK_STOCK", "CA"), _d("A-BLUE", "LOCK_STOCK", "CA")])
    assert dropped == 1 and [d.sku for d in kept] == ["A-BLUE"]


@dataclass
class _Item:
    product_id: str
    region: str


def test_keep_filters_priorities_and_hints():
    a = _p("p1", "A-1", {"CA"})
    c = Clearance.of([a], [a])
    items = [_Item("p1", "CA"), _Item("p1", "NJ"), _Item("p2", "CA")]
    assert c.keep(items) == [_Item("p1", "NJ"), _Item("p2", "CA")]
