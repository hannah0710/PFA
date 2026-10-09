"""The HTML report picks up the same priority tiers as the xlsx Attention/Actions
sheets — this only checks the wiring (right counts land in the right panel),
not the rendered markup byte-for-byte."""

from pfa_tools.tools.restock.rank import active_count, top_n
from pfa_tools.tools.restock.report.html import write_html
from pfa_tools.tools.restock.rules import engine
from pfa_tools.tools.restock.rules.priority import P0, P1, assess_priorities, index_by_product_region, priority_for_decision
from pfa_tools.tools.restock.wash import warehouse_names, wash_rows


def _run(raw_rows, n=50):
    products = top_n(wash_rows(raw_rows), n)
    warehouses = warehouse_names(products)
    decisions = engine.run(products, warehouses)
    priorities = assess_priorities(products, warehouses)
    return products, warehouses, decisions, priorities


def test_write_html_without_priorities_still_renders(tmp_path, raw_rows):
    """Old call sites (no `priorities` kwarg) keep working."""
    products, warehouses, decisions, _ = _run(raw_rows)
    path = write_html(
        tmp_path / "report.html",
        products,
        decisions,
        source="test",
        total_available=len(products),
        active=active_count(products),
    )
    html = path.read_text(encoding="utf-8")
    assert "<h1>" in html
    assert "Nothing to flag" in html  # no priorities passed -> nothing to flag


def test_attention_panel_lists_every_flagged_region(tmp_path, raw_rows):
    """A region lands on Attention for either reason: blocked (nothing
    viable) or viable-but-PX (see `RegionPriority.needs_attention`) — this
    fixture's real data has both."""
    products, warehouses, decisions, priorities = _run(raw_rows, n=200)
    path = write_html(
        tmp_path / "report.html",
        products,
        decisions,
        source="test",
        total_available=len(products),
        active=active_count(products),
        priorities=priorities,
    )
    html = path.read_text(encoding="utf-8")
    flagged = [p for p in priorities if p.needs_attention]
    if flagged:
        assert "blocked or PX" in html
        assert flagged[0].sku in html
    else:
        assert "Nothing to flag" in html


def test_decision_rows_carry_a_priority_badge(tmp_path, raw_rows):
    products, warehouses, decisions, priorities = _run(raw_rows, n=200)
    path = write_html(
        tmp_path / "report.html",
        products,
        decisions,
        source="test",
        total_available=len(products),
        active=active_count(products),
        priorities=priorities,
    )
    html = path.read_text(encoding="utf-8")
    if decisions:
        assert 'class="tier tier-' in html


def test_only_p2_and_below_are_hidden_behind_show_all(tmp_path, raw_rows):
    """Recommended actions shows P0/P1 by default; everything else (P2, and a
    PX that still produced a decision) is in the page but marked `is-extra`
    and only revealed by the "Show all" button — nothing is dropped, just
    collapsed so a long P2 tail doesn't bury the rows someone acts on today."""
    products, warehouses, decisions, priorities = _run(raw_rows, n=200)
    path = write_html(
        tmp_path / "report.html",
        products,
        decisions,
        source="test",
        total_available=len(products),
        active=active_count(products),
        priorities=priorities,
    )
    html = path.read_text(encoding="utf-8")
    if not decisions:
        return

    index = index_by_product_region(priorities)
    tiers = [priority_for_decision(d, index) for d in decisions]
    hidden = sum(1 for t in tiers if t not in (P0, P1))
    shown = len(decisions) - hidden

    assert html.count('class="is-extra"') == hidden
    if hidden:
        assert "btn-toggle" in html
        assert f"showing {shown} P0/P1" in html
        assert f"Show all ({len(decisions)})" in html
    else:
        assert "btn-toggle" not in html


def test_late_locks_get_a_listing_panel_and_column(tmp_path, raw_rows):
    from pfa_tools.tools.restock.models import Decision
    from pfa_tools.tools.restock.rules.lock_cover import listing_alerts

    products, _, _, _ = _run(raw_rows)
    late = Decision(
        sku=products[0].sku,
        product_id=products[0].product_id,
        action="LOCK_STOCK",
        quantity=480,
        quantity_cases=20,
        from_warehouse="CA",
        to_warehouse="CA",
        source_pool="expected-late",
        listing_risk=True,
        arrival_date="2026-11-15",
        sales_rank=1,
        details={"cover_days": 17.1, "arrival_days": 40, "stockout_gap_days": 22.9},
    )
    path = write_html(
        tmp_path / "report.html",
        products,
        [late],
        source="test",
        total_available=len(products),
        active=active_count(products),
        listing=listing_alerts([late]),
    )
    html = path.read_text(encoding="utf-8")
    assert "1 product will run out before late stock lands" in html
    # Once in the Actions row, once in the Listing panel's own wording.
    assert "期货 11-15 到货，预计 10-23 起断货约 23 天，请调整直播间 listing" in html
    assert "预计 10-23 起断货约 23 天，期货 11-15 到货，请调整直播间 listing" in html


def test_no_listing_panel_rows_without_late_locks(tmp_path, raw_rows):
    products, warehouses, decisions, _ = _run(raw_rows)
    path = write_html(
        tmp_path / "report.html",
        products,
        decisions,
        source="test",
        total_available=len(products),
        active=active_count(products),
    )
    assert "no listing to adjust" in path.read_text(encoding="utf-8")
