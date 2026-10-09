"""Against the 10-08 manual run (MT Vernon 2640). Needs the browser exports
in ~/Downloads — they hold real order data, so they stay out of the repo;
the test is skipped where they aren't."""

from collections import Counter
from pathlib import Path

import pytest

from pfa_tools.tools.fulfillment import arrived, classify, containers, pickup, scope
from pfa_tools.tools.fulfillment.settings import SORT_SHIP_DATE, Settings
from pfa_tools.tools.fulfillment.sources import legacy

D = Path.home() / "Downloads"
ORDERS = D / "mt_ca_orderfirst_20261008.json"
ETA = D / "mt_ca_c_eta2_20261008.json"
PICKUP = D / "MT_CA_提柜顺序_含取消日_20261008.xlsx"

pytestmark = pytest.mark.skipif(not (ORDERS.exists() and ETA.exists() and PICKUP.exists()), reason="10-08 files not here")


@pytest.fixture(scope="module")
def run():
    import openpyxl

    snap = legacy.load(ORDERS, ETA)
    # 10-08 counted the one inter-company order.
    settings = Settings(include_intercomp=True, pickup_sort=SORT_SHIP_DATE)
    orders, _ = scope.in_scope(snap.orders, snap.as_of, settings)
    sheet = list(openpyxl.load_workbook(PICKUP, read_only=True)["提柜顺序"].iter_rows(values_only=True))[1:]
    text = "\n".join(f"{r[1] if r[1] != '柜号未知' else ''}\t{r[2]}\t{r[4] or ''}" for r in sheet)
    c = classify.classify(orders)
    m = containers.match(orders, c, snap.container_locks, snap.incoming, arrived.parse(text, 2026), snap.as_of)
    return snap, orders, c, m, pickup.plan(orders, m, settings, snap.as_of), sheet


def test_abc(run):
    _, orders, c, *_ = run
    assert len(orders) == 271
    assert Counter(c.tier.values()) == {"A": 75, "B": 20, "C": 176}
    assert c.status_mismatch == []  # arrivalStatus == A, as found on 10-08


def test_173_of_176_ready_after_pickup(run):
    m = run[3]
    assert Counter(m.status.values())[containers.READY] == 173
    assert sorted(n for n, s in m.status.items() if s != containers.READY) == ["18307", "18921", "43868"]


def test_pickup_order_matches_the_sheet(run):
    rows, sheet = run[4], run[5]
    mine = [(r.loading_order.replace("2026", ""), len(r.orders), r.overdue, len(r.new_ready), r.cumulative)
            for r in rows if r.kind == pickup.KIND_PICK]
    theirs = [(str(r[2]), int(r[7]), int(r[8]), int(r[12]), int(r[13])) for r in sheet if r[0] != "—"]
    assert mine == theirs


def test_past_cancel_orders(run):
    snap, orders, *_ = run
    past = sorted(o.number for o in orders if o.cancel_date and o.cancel_date < snap.as_of)
    assert {"43806", "84240", "88248"} <= set(past)
