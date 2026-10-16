from transit_helpers import AS_OF, box, days

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.tools.transit import unload
from pfa_tools.tools.transit.settings import Settings

S = Settings(default_capacity=[2, 2, 2, 2, 2, 0, 0], horizon_days=10)


def _days(plan, warehouse="Vernon 2640"):
    return {d.day: d for d in plan[warehouse]}


def test_overflow_carries_to_next_day_and_weekend_unloads_nothing():
    # Thu 10/15: 3 arrive, capacity 2 → 1 waits; Fri: 1 waiting + 0 → done.
    plan = _days(unload.plan([box(AS_OF), box(AS_OF), box(AS_OF)], S, AS_OF))
    assert (plan[AS_OF].unloaded, plan[AS_OF].backlog, plan[AS_OF].level) == (2, 1, unload.BUSY)
    assert (plan[days(1)].unloaded, plan[days(1)].backlog, plan[days(1)].level) == (1, 0, unload.OK)

    # Sat 10/17 arrivals wait for Monday; 5 waiting is more than a day's work.
    plan = _days(unload.plan([box(days(2)) for _ in range(5)], S, AS_OF))
    assert [plan[days(i)].backlog for i in (2, 3, 4, 5)] == [5, 5, 3, 1]
    assert plan[days(2)].level == unload.OVER and plan[days(5)].level == unload.BUSY


def test_late_containers_count_today_stale_and_receiving_do_not():
    late = box(days(-5))
    stale = box(days(-60))
    receiving = box(days(-1), status=ep.TRANSPORT_RECEIVING)
    plan = _days(unload.plan([late, stale, receiving], S, AS_OF))
    assert plan[AS_OF].arriving == [late.key]


def test_offset_and_per_warehouse_capacity():
    s = S.model_copy(update={"eta_offset_days": 3, "capacity": {"Ethel": [1, 1, 1, 1, 1, 1, 1]}})
    plan = unload.plan([box(AS_OF, warehouse="Ethel"), box(AS_OF, warehouse="Ethel")], s, AS_OF)
    ethel = _days(plan, "Ethel")
    assert ethel[days(3)].arriving and ethel[days(3)].backlog == 1 and ethel[days(4)].backlog == 0


def test_no_warehouse_no_eta_and_parcels_are_left_out():
    assert unload.plan([box(None), box(AS_OF, warehouse=""), box(AS_OF, container="")], S, AS_OF) == {}
    loading = box(AS_OF, container="", status=ep.TRANSPORT_LOADING)  # number not known yet
    assert unload.plan([loading], S, AS_OF)["Vernon 2640"][0].arriving == [loading.key]
