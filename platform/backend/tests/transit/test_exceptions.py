from transit_helpers import AS_OF, box, days, hit

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.tools.transit import exceptions as ex
from pfa_tools.tools.transit.settings import Settings

S = Settings(overdue_grace_days=2, stale_days=30, receiving_stuck_days=3, order_window_days=3)


def kinds(c, settings=S):
    return [(i.group, i.kind, i.severity) for i in ex.for_container(c, settings, AS_OF)]


def test_late_after_grace_then_stale():
    assert kinds(box(days(-2))) == []
    assert kinds(box(days(-3))) == [(ex.LATE, "overdue", ex.MEDIUM)]
    assert kinds(box(days(-10))) == [(ex.LATE, "overdue", ex.HIGH)]
    assert kinds(box(days(-31))) == [(ex.STUCK, "stale", ex.LOW)]


def test_receiving_stuck_counts_from_receiving_start():
    assert kinds(box(days(-10), status=ep.TRANSPORT_RECEIVING, arrived=days(-3))) == []
    assert kinds(box(days(-10), status=ep.TRANSPORT_RECEIVING, arrived=days(-4))) == [
        (ex.STUCK, "receiving_stuck", ex.MEDIUM)
    ]


def test_doubtful_records():
    assert ("stuck", "flagged", "medium") in kinds(box(days(5), receive_abnormal=True))
    assert kinds(box(days(5), container="")) == []  # a parcel
    assert kinds(box(days(-10), container="")) == [(ex.LATE, "overdue", ex.LOW)]
    assert kinds(box(days(5), warehouse="")) == [(ex.STUCK, "no_warehouse", ex.LOW)]


def test_orders_waiting_on_a_late_container():
    c = box(days(5), orders=[
        hit("1", ship=days(4)),  # ships before the container arrives
        hit("2", ship=days(7)),  # 2 days after: inside the 3-day window
        hit("3", ship=days(20)),  # plenty of time
        hit("4", ship=days(10), cancel=days(4)),  # cancel date already missed
    ])
    found = {i.order_number: i.severity for i in ex.for_container(c, S, AS_OF) if i.group == ex.ORDERS}
    assert found == {"1": ex.HIGH, "2": ex.MEDIUM, "4": ex.HIGH}


def test_offset_moves_arrival_for_order_checks():
    c = box(days(5), orders=[hit("1", ship=days(12))])
    assert kinds(c) == []
    assert kinds(c, S.model_copy(update={"eta_offset_days": 6})) == [(ex.ORDERS, "order_late", ex.MEDIUM)]


def test_find_sorts_by_group_then_severity():
    issues = ex.find([box(days(-31)), box(days(-3)), box(days(-10))], S, AS_OF)
    assert [(i.group, i.severity) for i in issues] == [(ex.LATE, ex.HIGH), (ex.LATE, ex.MEDIUM), (ex.STUCK, ex.LOW)]


def test_one_issue_per_order_and_excluded_customers_skipped():
    a, b = hit("1", ship=days(1)), hit("1", ship=days(1))
    b.item = "y"
    temu = hit("2", ship=days(1))
    temu.customer = "DC Temu"
    issues = [i for i in ex.for_container(box(days(5), orders=[a, b, temu]), S, AS_OF) if i.group == ex.ORDERS]
    assert [(i.order_number, i.detail.split(" · ")[1]) for i in issues] == [("1", "x 10 件、y 10 件")]
