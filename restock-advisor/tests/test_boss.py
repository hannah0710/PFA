"""The boss's list: parsed from the text he sends, merged over the system."""

from pathlib import Path

from restock_advisor import boss
from restock_advisor.models import Decision, ProductRow

SAMPLE = (Path(__file__).parent / "fixtures" / "boss_2026-10-07.txt").read_text()


def test_the_sample_list_parses_completely():
    parsed = boss.parse(SAMPLE)
    assert parsed.errors == []
    assert len(parsed.lines) == 37
    first = parsed.lines[0]
    assert (first.warehouse, first.kind, first.base, first.quantity, first.urgent) == (
        "NJ(Ethel)", boss.KIND_RELEASE, "89156", 2400, False
    )


def test_headers_map_to_warehouse_and_operation():
    kinds = {(l.warehouse, l.kind) for l in boss.parse(SAMPLE).lines}
    assert kinds == {
        ("NJ(Ethel)", boss.KIND_RELEASE),
        ("NJ(Ethel)", boss.KIND_LOCK_ON_HAND),
        ("NJ(Ethel)", boss.KIND_LOCK_EXPECTED),
        ("NJ(Heller)", boss.KIND_LOCK_ON_HAND),
        ("CA", boss.KIND_LOCK_ON_HAND),
        ("CA", boss.KIND_TRANSFER),
        ("NJ(Ethel)", boss.KIND_TRANSFER),
        ("NJ(Heller)", boss.KIND_TRANSFER),
    }


def test_urgent_marks_are_read_even_after_a_space():
    lines = {(l.warehouse, l.base): l for l in boss.parse(SAMPLE).lines}
    assert lines[("CA", "89579")].urgent
    assert lines[("NJ(Heller)", "89579")].urgent  # "822PC ‼️"
    assert not lines[("CA", "84232")].urgent


def test_unreadable_lines_are_reported_not_dropped():
    parsed = boss.parse("Ethel仓释放\n89156 2400PC\n随便写点什么\n12345\n")
    assert len(parsed.lines) == 1
    assert [no for no, _, _ in parsed.errors] == [3, 4]


def test_an_item_before_any_header_is_an_error():
    assert boss.parse("89156 2400PC").errors


def product(sku, pid, case=24.0):
    return ProductRow(product_id=pid, sku=sku, case_pack=case)


def decision(sku, pid, action, wh, qty, pool=None, priority="P2"):
    return Decision(sku=sku, product_id=pid, action=action, from_warehouse=wh,
                    to_warehouse="NJ", quantity=qty, quantity_cases=int(qty // 24),
                    source_pool=pool, priority=priority)


def test_same_key_takes_the_boss_quantity_and_shows_the_systems():
    products = [product("24052-A", "a")]
    system = [decision("24052-A", "a", "LOCK_STOCK", "NJ(Ethel)", 696, "expected")]
    merged = boss.merge(system, boss.parse("Ethel仓期货\n24052 1200PC"), products)
    assert len(merged) == 1
    d = merged[0]
    assert (d.source, d.quantity, d.system_quantity, d.quantity_cases) == ("外部修改", 1200, 696, 50)
    assert "系统建议 696 件 → 外部需求 1,200 件" in d.note


def test_late_expected_counts_as_the_same_operation_as_expected():
    products = [product("24052-A", "a")]
    system = [decision("24052-A", "a", "LOCK_STOCK", "NJ(Ethel)", 696, "expected-late")]
    merged = boss.merge(system, boss.parse("Ethel仓期货\n24052 1200PC"), products)
    assert [d.source for d in merged] == ["外部修改"]


def test_opposite_directions_drop_the_system_decision():
    products = [product("89156-A", "a")]
    system = [
        decision("89156-A", "a", "LOCK_STOCK", "NJ(Ethel)", 480, "on-hand"),
        decision("89156-A", "a", "LOCK_STOCK", "NJ(Heller)", 480, "on-hand"),
    ]
    merged = boss.merge(system, boss.parse("Ethel仓释放\n89156 2400PC"), products)
    assert [(d.source, d.from_warehouse, d.action) for d in merged] == [
        ("外部修改", "NJ(Ethel)", "RELEASE_LOCK"),
        ("系统", "NJ(Heller)", "LOCK_STOCK"),  # other warehouse — untouched
    ]
    assert "与系统建议相反" in merged[0].note


def test_lock_and_transfer_are_not_a_conflict():
    products = [product("89579-A", "a")]
    system = [decision("89579-A", "a", "LOCK_STOCK", "CA", 240, "on-hand")]
    merged = boss.merge(system, boss.parse("洛杉矶锁定库存转电商仓\n89579 30PC‼️"), products)
    assert [(d.source, d.action) for d in merged] == [
        ("外部", "REPLENISH_RETAIL"), ("系统", "LOCK_STOCK"),
    ]


def test_boss_only_lines_are_added_urgent_ones_as_p0():
    products = [product("89579-A", "a", case=6)]
    merged = boss.merge([], boss.parse("洛杉矶锁定库存转电商仓\n89579 30PC‼️"), products)
    d = merged[0]
    assert (d.source, d.priority, d.to_warehouse, d.quantity_cases) == ("外部", "P0", "CA", 5)


def test_a_flavour_family_is_matched_on_its_base_number():
    products = [product(f"88873-{f}", f) for f in ("A_X", "B_Y", "C_Z", "D_W")]
    system = [decision("88873（4 口味，按 B_Y 计）", "B_Y", "REPLENISH_RETAIL", "CA", 120)]
    merged = boss.merge(system, boss.parse("洛杉矶锁定库存转电商仓\n88873 240PC"), products)
    assert [(d.sku, d.source, d.system_quantity) for d in merged] == [("88873（4 口味）", "外部修改", 120)]


def test_unknown_sku_and_part_cases_are_flagged():
    merged = boss.merge([], boss.parse("Heller仓锁定库存转电商仓\n89994 12000PC\n88350 180PC"),
                        [product("88350-A", "b")])
    assert "报表中无此商品" in merged[0].note and merged[0].quantity_cases is None
    assert "非整箱（箱规 24）" in merged[1].note
