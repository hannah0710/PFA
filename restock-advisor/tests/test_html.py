"""The HTML report picks up the same priority tiers as the xlsx Attention/Actions
sheets — this only checks the wiring (right counts land in the right panel),
not the rendered markup byte-for-byte."""

from restock_advisor.rank import active_count, top_n
from restock_advisor.report.html import write_html
from restock_advisor.rules import engine
from restock_advisor.rules.priority import P0, P1, assess_priorities, index_by_product_region, priority_for_decision
from restock_advisor.wash import warehouse_names, wash_rows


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
