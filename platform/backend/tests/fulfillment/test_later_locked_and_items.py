"""Orders past the window that are already fully locked, and each order's SKUs / cases."""

from datetime import date, timedelta

from helpers import AS_OF, line, order, snapshot

from pfa_tools.tools.fulfillment.compute import compute
from pfa_tools.tools.fulfillment.models import Line
from pfa_tools.tools.fulfillment.settings import Settings
from pfa_tools.tools.fulfillment.sources import live

HORIZON = AS_OF + timedelta(days=30)


def _row(oid, number, ship, total, lock, expected=0):
    return {"id": oid, "number": number, "expectedDate": f"{ship.isoformat()}T00:00:00.000+08:00",
            "quantityTotal": total, "quantityLock": lock, "quantityExpectedLock": expected}


def _detail(oid, number, ship, *subs):
    return {"order": {
        "id": oid, "number": number, "externalNumber": "@38357", "poNumber": "715676504", "statusName": "Confirmed",
        "expectedDate": f"{ship.isoformat()}T00:00:00.000+08:00", "customerName": "Burlington",
        "subs": [{"productId": f"p-{i}", "number": i, "name": f"Item {i}", "quantityTotal": q, "rate": r} for i, q, r in subs],
    }}


def test_candidates_are_past_the_horizon_and_locked_on_hand():
    later = HORIZON + timedelta(days=60)
    rows = [
        _row("a", "16605", later, 1200, 1200), _row("a", "16605", later, 1296, 1296),  # two lines, both full
        _row("b", "16606", later, 1200, 600),  # half locked
        _row("c", "16607", later, 1200, 1200, expected=1200),  # locked on in-transit stock
        _row("d", "16608", HORIZON, 1200, 1200),  # inside the horizon (read anyway)
    ]
    assert live.later_locked_candidates(rows, HORIZON) == ["a"]


def test_build_keeps_only_orders_whose_every_line_is_locked():
    later = HORIZON + timedelta(days=60)
    raw = {
        "warehouse_id": "w", "as_of": AS_OF.isoformat(), "horizon_days": 30,
        # 16605's lock rows cover both lines; 16609's cover one of its two lines.
        "lock_rows": [_row("a", "16605", later, 1200, 1200), _row("a", "16605", later, 1296, 1296),
                      _row("e", "16609", later, 1512, 1512)],
        "later_details": {
            "a": _detail("a", "16605", later, ("OD1", 1200, 24), ("OD2", 1296, 24)),
            "e": _detail("e", "16609", later, ("OD1", 1512, 24), ("OD3", 600, 24)),
        },
    }
    snap = live.build(raw)
    assert [o.number for o in snap.later_locked] == ["16605"]
    o = snap.later_locked[0]
    assert o.agent_no == "38357" and o.po_number == "715676504"
    assert all(l.short == 0 for l in o.lines)


def test_later_locked_lists_orders_past_the_window():
    far = AS_OF + timedelta(days=100)
    in_pull_past_window = order("2", AS_OF + timedelta(days=20), [line("x", 48, lock=48)])
    short = order("3", AS_OF + timedelta(days=20), [line("x", 48, lock=24)])
    excluded = order("4", AS_OF + timedelta(days=20), [line("x", 48, lock=48)], customer="DC Temu")
    snap = snapshot([order("1", AS_OF, [line("x", 24, lock=24)]), in_pull_past_window, short, excluded])
    snap.later_locked = [order("5", far, [line("y", 24, lock=24)])]
    r = compute(snap, Settings(), window_days=10)
    assert [o["number"] for o in r["later_locked"]] == ["2", "5"]
    assert r["summary"]["later_locked"] == 2
    assert [o["number"] for o in r["ready_now"]] == ["1"]


def test_orders_carry_their_skus_and_cases():
    o = order("1", AS_OF, [
        Line(item="OD1", product_id="p1", name="Item 1", quantity=1872, case_pack=24, lock_total=1872),
        Line(item="OD2", product_id="p2", name="Item 2", quantity=10, lock_total=0, free=10),
    ])
    r = compute(snapshot([o]), Settings())
    got = r["ready_now"][0]
    assert [(i["item"], i["quantity"], i["case_pack"], i["cases"]) for i in got["items"]] == [
        ("OD1", 1872, 24, 78), ("OD2", 10, 0, None),
    ]
    assert got["cases"] == 78 and got["cases_complete"] is False
    assert [(i["lock_on_hand"], i["from_free"]) for i in got["items"]] == [(1872, 0), (0, 10)]
