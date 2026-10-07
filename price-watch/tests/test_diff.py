from datetime import datetime, timezone
from decimal import Decimal

from price_watch.diff import diff_runs, normalize, recently_updated
from price_watch.store import SkuPrice


def sku(number, price, update_time=None):
    return SkuPrice(number, "id-" + number, "名", "Name", "Cat", "$", price, update_time, None)


def run(**prices):
    return {number: sku(number, price) for number, price in prices.items()}


def test_changed_price_reports_old_new_and_pct():
    diff = diff_runs(run(A=2.00), run(A=2.50))
    (change,) = diff.changed
    assert (change.old, change.new, change.delta) == (Decimal("2.0000"), Decimal("2.5000"), Decimal("0.5000"))
    assert change.pct == 0.25


def test_unchanged_and_float_noise_are_not_reported():
    assert diff_runs(run(A=0.75, B=2.05), run(A=0.75, B=2.0500000001)).is_empty
    assert diff_runs(run(A=0.1 + 0.2), run(A=0.3)).is_empty


def test_newly_set_and_cleared_treat_zero_and_missing_alike():
    diff = diff_runs(run(A=0, B=None, C=1.5, D=1.5), run(A=1.0, B=1.0, C=0, D=None))
    assert [c.sku.sku for c in diff.newly_set] == ["A", "B"]
    assert [c.sku.sku for c in diff.cleared] == ["C", "D"]
    assert not diff.changed
    assert diff_runs(run(A=0), run(A=None)).is_empty


def test_added_and_removed_skus_stay_out_of_the_change_list():
    diff = diff_runs(run(A=1.0, GONE=2.0), run(A=1.0, NEW=3.0))
    assert [s.sku for s in diff.added] == ["NEW"]
    assert [s.sku for s in diff.removed] == ["GONE"]
    assert not diff.changed and not diff.newly_set and not diff.cleared


def test_changes_sorted_by_largest_move_first():
    diff = diff_runs(run(A=10, B=10, C=10), run(A=10.5, B=7, C=11))
    assert [c.sku.sku for c in diff.changed] == ["B", "C", "A"]


def test_normalize():
    assert normalize(None) is None and normalize(0) is None
    assert normalize(2.05) == Decimal("2.0500")


def test_recently_updated_uses_the_portal_edit_time():
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    current = {
        "NEW": sku("NEW", 1.0, "2026-10-05T21:12:37.700+08:00"),
        "OLD": sku("OLD", 1.0, "2026-07-01T10:00:00+08:00"),
        "NEVER": sku("NEVER", 1.0, None),
        "UNPRICED": sku("UNPRICED", 0, "2026-10-06T10:00:00+08:00"),
    }
    assert [s.sku for s in recently_updated(current, now, days=30)] == ["NEW"]
