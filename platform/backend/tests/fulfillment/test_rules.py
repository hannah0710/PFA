from datetime import date

from helpers import AS_OF, incoming, line, lock, order, snapshot

from pfa_tools.tools.fulfillment import arrived, classify, containers, pickup, scope
from pfa_tools.tools.fulfillment.compute import compute
from pfa_tools.tools.fulfillment.models import split_order_no
from pfa_tools.tools.fulfillment.settings import SORT_BIG_CUSTOMER, SORT_SHIP_DATE, Settings

D = date


# --- order numbers -------------------------------------------------------------


def test_agent_no_is_split_off_the_order_number():
    assert split_order_no("85309 - @41411") == ("85309", "41411")
    assert split_order_no("85309", "@41411") == ("85309", "41411")
    assert split_order_no("43988", "") == ("43988", "")


# --- scope -------------------------------------------------------------------


def test_window_keeps_overdue_and_drops_later_orders():
    s = Settings(window_days=7)
    early = order("1", D(2026, 9, 1), [])
    edge = order("2", D(2026, 10, 15), [])
    late = order("3", D(2026, 10, 16), [])
    kept, out = scope.in_scope([early, edge, late], AS_OF, s)
    assert [o.number for o in kept] == ["1", "2"]
    assert out == {scope.OUT_BEYOND_WINDOW: 1}


def test_excluded_and_intercomp_customers():
    orders = [
        order("1", AS_OF, [], customer="DC Temu"),
        order("2", AS_OF, [], customer="MY TRADING INC"),
        order("3", AS_OF, [], customer="MY SALES LLC"),
        order("4", AS_OF, [], customer="Five Below"),
    ]
    kept, _ = scope.in_scope(orders, AS_OF, Settings())
    assert [o.number for o in kept] == ["4"]
    kept, _ = scope.in_scope(orders, AS_OF, Settings(include_intercomp=True))
    assert [o.number for o in kept] == ["3", "4"]


def test_dc_temu_is_also_matched_by_customer_id():
    o = order("1", AS_OF, [], customer="Temu (renamed)", customer_id="889ce4bd-f3d9-4aa1-98e0-9db5fe7518bb")
    assert scope.why_out(o, AS_OF, Settings()) == scope.OUT_EXCLUDED


def test_big_customer_matches_by_name_contained():
    s = Settings()
    assert scope.is_big_customer("Burlington Merchandising Corp", s)
    assert scope.is_big_customer("Five Below", s)
    assert not scope.is_big_customer("Dollar King LA", s)


# --- A / B / C ---------------------------------------------------------------


def test_a_when_every_line_is_locked_on_hand():
    o = order("1", AS_OF, [line("x", 10, lock=10), line("y", 5, lock=8, expected=3)])
    assert classify.classify([o]).tier == {"1": "A"}


def test_expected_locks_dont_count_as_on_hand():
    o = order("1", AS_OF, [line("x", 10, lock=10, expected=4)])
    c = classify.classify([o])
    assert c.tier == {"1": "C"} and c.lines[("1", "x")].remaining == 4


def test_free_stock_goes_to_the_earliest_ship_date_first():
    first = order("1", D(2026, 10, 1), [line("x", 10, free=10)])
    second = order("2", D(2026, 10, 2), [line("x", 10, free=10)])
    c = classify.classify([second, first])
    assert c.tier == {"1": "B", "2": "C"}


def test_same_day_the_bigger_order_takes_free_stock_first():
    small = order("1", AS_OF, [line("x", 6, free=10)])
    big = order("2", AS_OF, [line("x", 10, free=10), line("y", 5, lock=5)])
    c = classify.classify([small, big])
    assert c.tier == {"2": "B", "1": "C"}


def test_a_c_order_still_takes_free_stock_for_its_lines():
    """As on 10-08: the C line's remaining shortfall is net of free stock."""
    o = order("1", AS_OF, [line("x", 48, lock=48, expected=48, free=24)])
    state = classify.classify([o]).lines[("1", "x")]
    assert (state.short, state.from_free, state.remaining) == (48, 24, 24)


def test_header_status_disagreeing_with_lines_is_reported():
    o = order("1", AS_OF, [line("x", 10)], arrival_status="Arrived")
    assert classify.classify([o]).status_mismatch == [("1", "Arrived", "C")]


# --- the arrived list ------------------------------------------------------------


def test_pasted_list_reads_containers_loading_orders_and_dates():
    text = (
        "CSGU6408156\t2026-09-24 00:00:00\n"
        "CCLU7785520  到港日期:2026-9-29\n"
        "United-161 10/3\n"
        "2026年MT-171\n"
        "TGBU4888317\t2026United-130\n"
        "随便\n"
    )
    parsed = arrived.parse(text, 2026)
    got = [(e.container, e.loading, e.on) for e in parsed.entries]
    assert got == [
        ("CSGU6408156", "", D(2026, 9, 24)),
        ("CCLU7785520", "", D(2026, 9, 29)),
        ("", "UNITED-161", D(2026, 10, 3)),
        ("", "MT-171", None),
        ("TGBU4888317", "UNITED-130", None),
    ]
    assert parsed.errors == [(6, "随便")]


def test_loading_order_spellings_match():
    assert {arrived.loading_key(t) for t in ("2026United-109", "United-109", "united-109")} == {"UNITED-109"}
    assert {arrived.loading_key(t) for t in ("2026MT-171", "26MT-171", "2026年MT-171", "MT-171")} == {"MT-171"}


# --- containers ------------------------------------------------------------------


def _c_order(number, ship, item="x", qty=10, **kw):
    return order(number, ship, [line(item, qty, lock=qty, expected=qty)], **kw)


def _match(orders, locks, text="", incoming_rows=()):
    c = classify.classify(orders)
    return containers.match(orders, c, locks, list(incoming_rows), arrived.parse(text, 2026), AS_OF)


def test_loading_order_matches_first_container_number_second():
    o1 = _c_order("1", AS_OF)
    o2 = _c_order("2", AS_OF, item="y")
    locks = [lock("1", "x", 10, container="", loading="2026MT-171"),
             lock("2", "y", 10, container="CSGU6408156", loading="2026United-155")]
    m = _match([o1, o2], locks, "MT-171\nCSGU6408156")
    assert m.status == {"1": containers.READY, "2": containers.READY}


def test_partial_and_waiting():
    o = order("1", AS_OF, [line("x", 10, lock=10, expected=10), line("y", 10, lock=10, expected=10)])
    locks = [lock("1", "x", 10, loading="MT-1"), lock("1", "y", 10, loading="MT-2")]
    assert _match([o], locks, "MT-1").status == {"1": containers.PARTIAL}
    assert _match([o], locks, "MT-9").status == {"1": containers.WAITING}


def test_a_line_needs_all_its_containers_and_enough_locked():
    o = _c_order("1", AS_OF, qty=10)
    two = [lock("1", "x", 5, loading="MT-1"), lock("1", "x", 5, loading="MT-2")]
    m = _match([o], two, "MT-1")
    assert m.lines[0].state == containers.LINE_NOT_ARRIVED
    short = [lock("1", "x", 6, loading="MT-1")]
    assert _match([o], short, "MT-1").lines[0].state == containers.LINE_SHORT_LOCKED


def test_without_a_list_eta_passed_counts_as_arrived_but_not_ancient_records():
    o1 = _c_order("1", AS_OF, item="x")
    o2 = _c_order("2", AS_OF, item="y")
    o3 = _c_order("3", AS_OF, item="z")
    locks = [lock("1", "x", 10, loading="MT-1", eta=D(2026, 10, 1)),
             lock("2", "y", 10, loading="MT-2", eta=D(2026, 10, 20)),
             lock("3", "z", 10, loading="PRIME-3", eta=D(2025, 5, 6))]
    c = classify.classify([o1, o2, o3])
    m = containers.match([o1, o2, o3], c, locks, [], arrived.ArrivedList(), AS_OF, stale_before=D(2026, 8, 9))
    assert m.status == {"1": containers.READY, "2": containers.WAITING, "3": containers.WAITING}
    assert m.lines[2].stale == ["PRIME-3"]


def test_alternative_containers_need_enough_unlocked():
    o = _c_order("1", AS_OF)
    locks = [lock("1", "x", 10, loading="PRIME-3")]
    rows = [incoming("x", 100, 95, loading="United-156"), incoming("x", 100, 80, loading="United-161")]
    m = _match([o], locks, "United-156\nUnited-161", rows)
    alts = containers.alternatives(m.lines[0], m, rows)
    assert [a.key for a in alts] == ["UNITED-161"]


# --- pickup order ----------------------------------------------------------------


def _plan(orders, locks, text, sort):
    m = _match(orders, locks, text)
    return pickup.plan(orders, m, Settings(pickup_sort=sort), AS_OF)


def test_by_ship_date_and_ties_go_to_the_container_more_orders_need():
    day1 = _c_order("1", D(2026, 10, 1), item="a")
    day2a = _c_order("2", D(2026, 10, 2), item="b")
    day2b = _c_order("3", D(2026, 10, 2), item="c")
    later = _c_order("4", D(2026, 10, 9), item="d")
    locks = [lock("1", "a", 10, loading="MT-1"), lock("2", "b", 10, loading="MT-2"),
             lock("3", "c", 10, loading="MT-3"), lock("4", "d", 10, loading="MT-3")]
    rows = _plan([day1, day2a, day2b, later], locks, "MT-1\nMT-2\nMT-3\nMT-4", SORT_SHIP_DATE)
    picks = [r for r in rows if r.kind == pickup.KIND_PICK]
    assert [r.key for r in picks] == ["MT-1", "MT-3", "MT-2"]
    assert [r.kind for r in rows[3:]] == [pickup.KIND_IDLE]  # MT-4: nothing depends on it


def test_an_order_counts_once_its_last_container_is_picked():
    two = order("1", AS_OF, [line("a", 10, lock=10, expected=10), line("b", 10, lock=10, expected=10)])
    locks = [lock("1", "a", 10, loading="MT-1"), lock("1", "b", 10, loading="MT-2")]
    rows = _plan([two], locks, "MT-1\nMT-2", SORT_SHIP_DATE)
    assert [(len(r.new_ready), r.cumulative) for r in rows] == [(0, 0), (1, 1)]


def test_by_big_customer_cancel_date():
    shop = _c_order("1", D(2026, 10, 1), item="a", customer="Dollar King LA")
    burl = _c_order("2", D(2026, 10, 7), item="b", customer="Burlington", cancel=D(2026, 10, 13))
    five = _c_order("3", D(2026, 10, 3), item="c", customer="Five Below", cancel=D(2026, 10, 15))
    locks = [lock("1", "a", 10, loading="MT-1"), lock("2", "b", 10, loading="MT-2"), lock("3", "c", 10, loading="MT-3")]
    rows = _plan([shop, burl, five], locks, "MT-1\nMT-2\nMT-3", SORT_BIG_CUSTOMER)
    assert [r.key for r in rows] == ["MT-2", "MT-3", "MT-1"]


def test_past_cancel_dates_are_flagged():
    o = _c_order("43806", D(2026, 10, 9), customer="Dwise Inc", cancel=D(2026, 9, 21))
    rows = _plan([o], [lock("43806", "x", 10, loading="MT-1")], "MT-1", SORT_SHIP_DATE)
    assert rows[0].past_cancel == ["43806"]
    assert pickup.order_line(o, AS_OF) == "Ship 10/09 / Cancel 09/21 ⚠已过 43806 Dwise Inc"


def test_order_line_shows_po_number():
    o = _c_order("18024", D(2026, 10, 7), customer="Burlington", cancel=D(2026, 10, 13))
    o.agent_no, o.po_number = "41811", "7787168006"
    assert pickup.order_line(o, AS_OF) == "Ship 10/07 / Cancel 10/13 18024 @41811 PO#7787168006 Burlington"


# --- whole result -----------------------------------------------------------------


def test_orders_gone_since_the_last_pull_are_listed():
    before = snapshot([_c_order("1", AS_OF), _c_order("2", AS_OF, item="y")])
    now = snapshot([_c_order("1", AS_OF)], confirmed=["1"])
    diff = compute(now, Settings(), previous=before)["diff"]
    assert [o["number"] for o in diff["gone"]] == ["2"]


def test_b_orders_say_what_to_lock():
    o = order("1", AS_OF, [line("x", 10, lock=4, free=20), line("y", 5, lock=5)])
    ready = compute(snapshot([o]), Settings())["ready_now"]
    assert ready[0]["needs_lock"] and [l["item"] for l in ready[0]["to_lock"]] == ["x"]


def test_eta_within_the_grace_days_counts_as_arrived():
    o = _c_order("1", AS_OF)
    locks = [lock("1", "x", 10, loading="MT-1", eta=D(2026, 10, 15))]
    c = classify.classify([o])
    for grace, status in ((7, containers.READY), (6, containers.WAITING)):
        m = containers.match([o], c, locks, [], arrived.ArrivedList(), AS_OF, grace_days=grace)
        assert m.status == {"1": status}, grace
