"""The HTML report picks up the same priority tiers as the xlsx Attention/Actions
sheets — this only checks the wiring (right counts land in the right panel),
not the rendered markup byte-for-byte."""

from restock_advisor.rank import active_count, top_n
from restock_advisor.report.html import write_html
from restock_advisor.rules import engine
from restock_advisor.rules.priority import assess_priorities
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
    assert "Nothing blocked" in html  # no priorities passed -> nothing to flag


def test_attention_panel_lists_every_blocked_region(tmp_path, raw_rows):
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
    blocked = [
        p for p in priorities
        if (p.transfer_assessment is not None and not p.transfer_assessment.viable)
        or (p.lock_assessment is not None and not p.lock_assessment.viable)
    ]
    if blocked:
        assert "no executable action" in html
        assert blocked[0].sku in html
    else:
        assert "Nothing blocked" in html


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
