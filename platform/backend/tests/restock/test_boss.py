"""The boss's list: parsed from the text he sends, merged over the system."""

from pathlib import Path

from pfa_tools.tools.restock import boss
from pfa_tools.tools.restock.models import Decision, ProductRow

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


def product(sku, pid, case=24.0, wid="", number=""):
    return ProductRow(product_id=pid, sku=sku, case_pack=case,
                      wholesale_product_id=wid, wholesale_number=number)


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
    products = [product(f"88873-{f}", f, wid="w88873", number="88873")
                for f in ("A_X", "B_Y", "C_Z", "D_W")]
    system = [decision("88873（4 口味，按 B_Y 计）", "B_Y", "REPLENISH_RETAIL", "CA", 120)]
    merged = boss.merge(system, boss.parse("洛杉矶锁定库存转电商仓\n88873 240PC"), products)
    assert [(d.sku, d.source, d.system_quantity) for d in merged] == [("88873（4 口味）", "外部修改", 120)]


def test_unknown_sku_and_part_cases_are_flagged():
    merged = boss.merge([], boss.parse("Heller仓锁定库存转电商仓\n89994 12000PC\n88350 180PC"),
                        [product("88350-A", "b")])
    assert "报表中无此商品" in merged[0].note and merged[0].quantity_cases is None
    part = merged[1]
    assert (part.quantity, part.quantity_cases) == (168, 7)  # 180 pcs = 7.5 cases → 7
    assert "非整箱：180 件 ÷ 箱规 24 = 7.50 箱，按 7 箱 = 168 件" in part.note


def test_under_one_case_rounds_down_to_zero_and_says_so():
    d = boss.merge([], boss.parse("Ethel仓现货\n88350 12PC"), [product("88350-A", "b")])[0]
    assert (d.quantity, d.quantity_cases) == (0, 0)
    assert "不足一箱" in d.note



# --- matching what people actually write --------------------------------------


def test_a_wholesale_number_finds_its_retail_sku():
    """24051-12 is the wholesale number of retail 24051-B (10-08)."""
    products = [product("24051-A", "a", wid="w1"), product("24051-B", "b", wid="w2", number="24051-12")]
    matches, problem = boss.match("24051-12", products)
    assert [p.sku for p in matches] == ["24051-B"] and problem == ""


def test_hyphenated_codes_parse():
    parsed = boss.parse("Ethel仓现货\n24051-12 600PC\n60393-4-COLOR_MIXING 48PC")
    assert parsed.errors == []
    assert [l.base for l in parsed.lines] == ["24051-12", "60393-4-COLOR_MIXING"]


def test_a_code_matching_unrelated_products_is_flagged_not_guessed():
    products = [product("24051-A", "a", wid="w1"), product("24051-B", "b", wid="w2")]
    merged = boss.merge([], boss.parse("Ethel仓现货\n24051 600PC"), products)
    assert "匹配到多个货号" in merged[0].note
    assert merged[0].product_id == "boss:24051"


def test_exact_retail_sku_and_prefix_still_match():
    products = [product("89156-A", "a", wid="w1")]
    assert boss.match("89156-A", products)[0] and boss.match("89156", products)[0]


def test_merged_same_product_rows_match_either_code():
    products = [product("RE89212-A + 89212-A", "merged:x", wid="w1")]
    assert boss.match("RE89212", products)[0] and boss.match("89212", products)[0]


def test_other_wordings_of_transfer_to_ecommerce_are_understood():
    for header in ("Ethel仓锁定库存调拨电商仓", "Ethel调拨电商仓", "Ethel仓转电商"):
        parsed = boss.parse(f"{header}\n24052 720PC")
        assert parsed.errors == [], header
        assert parsed.lines[0].kind == boss.KIND_TRANSFER


def test_items_under_an_unread_header_say_so():
    parsed = boss.parse("Ethel仓乱写\n24052 720PC")
    assert parsed.errors[1][2] == "上面的标题行没识别出来"


def test_every_external_line_is_p0():
    products = [product("24052-A", "a")]
    system = [decision("24052-A", "a", "LOCK_STOCK", "NJ(Ethel)", 696, "expected", priority="P2")]
    merged = boss.merge(system, boss.parse("Ethel仓期货\n24052 1200PC\n\n洛杉矶锁定库存转电商仓\n24052 240PC"), products)
    assert [d.priority for d in merged] == ["P0", "P0"]
    assert merged[0].reason == "外部 adhoc 需求；外部需求统一 P0（系统 P2）"
    assert merged[1].reason == "外部 adhoc 需求；外部需求统一 P0"


def test_a_futures_note_after_the_quantity_is_read_either_bracket_width():
    parsed = boss.parse("Ethel仓释放\n87144 1200PC(期货）\n88217 480PC\n\n洛杉矶释放\n60156 1080PC（期货）\n")
    assert parsed.errors == []
    notes = {(l.base, l.pool_note, l.pool) for l in parsed.lines}
    assert notes == {("87144", "期货", "locked-expected"), ("88217", None, None), ("60156", "期货", "locked-expected")}
    assert parsed.lines[0].operation_zh == "锁定库存释放（期货）"
    assert all(l.kind == boss.KIND_RELEASE for l in parsed.lines)


def test_a_futures_release_says_so_and_still_replaces_the_systems_release():
    products = [product("87144-A", "a")]
    system = [decision("87144-A", "a", "RELEASE_LOCK", "NJ(Ethel)", 480, "locked-local")]
    merged = boss.merge(system, boss.parse("Ethel仓释放\n87144 1200PC(期货）"), products)
    assert len(merged) == 1
    d = merged[0]
    assert (d.source, d.source_pool, d.quantity) == ("外部修改", "locked-expected", 1200)
    assert "释放期货锁定" in d.reason


def test_a_line_note_overrides_the_lock_headers_pool():
    line = boss.parse("Ethel仓现货\n60603 360PC（期货）‼️").lines[0]
    assert (line.pool, line.kind, line.urgent) == ("expected", boss.KIND_LOCK_EXPECTED, True)


def test_the_whole_10_09_list_parses():
    text = (Path(__file__).parent / "fixtures" / "boss_2026-10-09.txt").read_text()
    parsed = boss.parse(text)
    assert parsed.errors == [] and len(parsed.lines) == 65


def test_a_code_missing_from_the_report_takes_its_case_pack_from_the_master():
    master = [{"id": "w84197", "number": "84197", "saleCaseRate": 24, "name": "Toy"}]
    merged = boss.merge([], boss.parse("洛杉矶释放\n84197 600PC\nOL87236 600PC"), [], master=master)
    found, missing = merged
    assert found.quantity_cases == 25
    assert "箱规按商品主数据（24 件/箱）" in found.note
    assert missing.quantity_cases is None and "报表中无此商品" in missing.note


def test_a_misspelt_warehouse_is_still_read():
    """10-11: 「Helle仓期货」 dropped the r — and the 8 lines under it."""
    parsed = boss.parse("Helle仓期货\nOL87121 1200PC\n\nEthl仓释放\n89156 240PC\n\nCA仓现货\n24052 240PC\n\nVernon转电商仓\n24052 24PC")
    assert parsed.errors == []
    assert [l.warehouse for l in parsed.lines] == ["NJ(Heller)", "NJ(Ethel)", "CA", "CA"]


def test_an_unrelated_word_is_not_taken_for_a_warehouse():
    assert boss.parse("Hello仓期货\n24052 240PC").errors  # too far from any warehouse name


def test_cross_region_headers_are_read():
    parsed = boss.parse(
        "美西调美东\n89156 240PC\n\n美东调美西\n24052 120PC\n\nEthel调美西\n24053 48PC\n\n洛杉矶仓调拨到美东\n30104 96PC"
    )
    assert parsed.errors == []
    got = [(l.warehouse, l.to_region, l.kind) for l in parsed.lines]
    assert got == [
        ("CA", "NJ", boss.KIND_CROSS), ("NJ", "CA", boss.KIND_CROSS),
        ("NJ(Ethel)", "CA", boss.KIND_CROSS), ("CA", "NJ", boss.KIND_CROSS),
    ]


def test_ecommerce_transfer_headers_are_not_taken_for_cross_region():
    for header in ("洛杉矶锁定库存转电商仓", "Ethel仓锁定库存调拨电商仓", "Heller仓转电商", "Ethel调拨电商仓"):
        assert boss.parse(f"{header}\n24052 720PC").lines[0].kind == boss.KIND_TRANSFER, header


def test_a_written_region_replaces_the_systems_cross_transfer_from_either_warehouse():
    from pfa_tools.tools.restock.report.labels import chinese_action

    products = [product("24052-A", "a")]
    system = [Decision(sku="24052-A", product_id="a", action="CROSS_REGION_TRANSFER", from_warehouse="NJ(Heller)",
                       to_warehouse="CA", quantity=240, quantity_cases=10, priority="P1")]
    merged = boss.merge(system, boss.parse("美东调美西\n24052 480PC"), products)
    assert len(merged) == 1
    d = merged[0]
    assert (d.source, d.quantity, d.system_quantity, d.to_warehouse) == ("外部修改", 480, 240, "CA")
    assert chinese_action(d) == "美东调美西"


def test_a_code_with_letters_then_a_hyphen_parses():
    parsed = boss.parse("Ethel仓现货\nST-30203 160PC\nOL87121 1200PC\n60393-4-COLOR_MIXING 48PC\n24051-12 600PC")
    assert parsed.errors == []
    assert [l.base for l in parsed.lines] == ["ST-30203", "OL87121", "60393-4-COLOR_MIXING", "24051-12"]


def test_the_10_15_list_parses_with_returns_and_remarks():
    text = (Path(__file__).parent / "fixtures" / "boss_2026-10-15.txt").read_text()
    parsed = boss.parse(text)
    assert parsed.errors == []
    ret = [l for l in parsed.lines if l.kind == boss.KIND_RETURN]
    assert [(l.base, l.warehouse, l.quantity) for l in ret] == [("69302", "NJ(Heller)", 9600)]
    remarks = [(l.base, l.warehouse, l.remark) for l in parsed.lines if l.remark]
    assert remarks == [("87119", "NJ(Ethel)", "释放后立即锁定客户订单"), ("87119", "NJ(Heller)", "释放后立即锁定客户订单")]
    assert sum(l.urgent for l in parsed.lines) == 6


def test_what_follows_the_quantity():
    t = boss._tail
    assert t("") == (False, None, "")
    assert t("（期货）") == (False, "期货", "")
    assert t("(期货）‼️") == (True, "期货", "")
    assert t("‼️") == (True, None, "")
    assert t("（释放后立即锁定客户订单）") == (False, None, "释放后立即锁定客户订单")
    assert t(" 给 Burlington 用 ‼️") == (True, None, "给 Burlington 用")
    assert t("（期货）给客户") == (False, "期货", "给客户")


def test_a_remark_goes_into_the_note():
    d = boss.merge([], boss.parse("Ethel仓释放\n87119 2520PC（释放后立即锁定客户订单）"), [product("87119-A", "a")])[0]
    assert d.note.startswith("外部备注：释放后立即锁定客户订单")


def test_a_return_to_wholesale_drops_the_systems_transfer_there():
    from pfa_tools.tools.restock.report.labels import chinese_action

    products = [product("69302-A", "a")]
    system = [decision("69302-A", "a", "REPLENISH_RETAIL", "NJ(Heller)", 480)]
    merged = boss.merge(system, boss.parse("Heller电商仓库存退回Heller批发仓\n69302 9600PC"), products)
    assert len(merged) == 1
    d = merged[0]
    assert (d.action, d.from_warehouse, d.to_warehouse, d.quantity) == ("RETURN_TO_WHOLESALE", "NJ(Heller)", "NJ(Heller)", 9600)
    assert "与系统建议相反：锁定库存转电商仓" in d.note
    assert chinese_action(d) == "Heller电商仓退回批发仓"


def test_the_unit_decides_pieces_or_cases():
    parsed = boss.parse("Ethel仓释放\n89156 2400PC\n89157 10CS\n89158 3 cs ‼️\n89159 5箱\n89160 48\n89161 12CASES\n")
    assert parsed.errors == []
    units = {l.base: (l.quantity, l.unit) for l in parsed.lines}
    assert units == {
        "89156": (2400, boss.UNIT_PC), "89157": (10, boss.UNIT_CS), "89158": (3, boss.UNIT_CS),
        "89159": (5, boss.UNIT_CS), "89160": (48, boss.UNIT_PC), "89161": (12, boss.UNIT_CS),
    }
    assert parsed.lines[2].urgent


def test_cases_are_turned_into_pieces_with_the_case_pack():
    products = [product("89157-A", "p1", case=24.0)]
    [d] = boss.merge([], boss.parse("Ethel仓释放\n89157 10CS"), products)
    assert (d.quantity, d.quantity_cases) == (240, 10)
    assert "10 箱 × 箱规 24 = 240 件" in d.note


def test_cases_replace_a_system_suggestion_in_pieces():
    products = [product("89157-A", "p1", case=24.0)]
    system = [decision("89157-A", "p1", boss.RELEASE_LOCK, "NJ(Ethel)", 480)]
    [d] = boss.merge(system, boss.parse("Ethel仓释放\n89157 5CS"), products)
    assert (d.quantity, d.quantity_cases, d.system_quantity) == (120, 5, 480)
    assert "系统建议 480 件 → 外部需求 120 件" in d.note


def test_cases_without_a_case_pack_are_flagged_not_guessed():
    [d] = boss.merge([], boss.parse("Ethel仓释放\n99999 4CS"), [])
    assert (d.quantity, d.quantity_cases) == (None, 4)
    assert "没有箱规" in d.note


def test_part_cases_are_rounded_down():
    products = [product("89157-A", "p1", case=24.0)]
    [d] = boss.merge([], boss.parse("Ethel仓释放\n89157 2.5CS"), products)
    assert (d.quantity, d.quantity_cases) == (48, 2)
