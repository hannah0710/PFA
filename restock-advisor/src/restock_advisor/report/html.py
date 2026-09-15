"""A self-contained HTML review page for a run."""

from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from jinja2 import Environment
from markupsafe import Markup

from restock_advisor.models import Decision, ProductRow
from restock_advisor.wash import thumbnail_url

_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Restock Review — {{ generated }}</title>
<style>
  :root {
    --bg: #f6f7f9; --panel: #ffffff; --ink: #17191c; --muted: #6b7280;
    --line: #e3e6ea; --accent: #1f3864; --warn: #b45309; --bad: #b91c1c;
    --good: #15803d;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #14161a; --panel: #1c1f24; --ink: #e8eaed; --muted: #9aa2ad;
      --line: #2c313a; --accent: #8ab4f8; --warn: #fbbf24; --bad: #f87171;
      --good: #4ade80;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 24px 16px 48px; background: var(--bg); color: var(--ink);
         font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  .wrap { max-width: 1500px; margin: 0 auto; }
  h1 { font-size: 20px; margin: 0 0 4px; }
  .sub { color: var(--muted); margin-bottom: 20px; }
  .cards { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 24px; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
          padding: 12px 16px; min-width: 150px; flex: 1 1 150px; }
  .card .k { color: var(--muted); font-size: 12px; text-transform: uppercase;
             letter-spacing: .04em; }
  .card .v { font-size: 22px; font-weight: 600; margin-top: 2px; }
  .panel { background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
           overflow: hidden; margin-bottom: 24px; }
  .panel h2 { font-size: 15px; margin: 0; padding: 12px 16px; border-bottom: 1px solid var(--line); }
  .empty { padding: 16px; color: var(--muted); font-style: italic; }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; font-size: 13px; }
  th, td { padding: 8px 10px; text-align: left; border-bottom: 1px solid var(--line);
           vertical-align: top; white-space: nowrap; }
  th { position: sticky; top: 0; background: var(--panel); font-size: 12px;
       color: var(--muted); text-transform: uppercase; letter-spacing: .04em; z-index: 1; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  tbody tr:hover { background: rgba(127,127,127,.07); }
  img.thumb { width: 44px; height: 44px; object-fit: contain; border-radius: 6px;
              background: #fff; border: 1px solid var(--line); }
  .sku { font-weight: 600; }
  .desc { color: var(--muted); white-space: normal; max-width: 320px; display: block; }
  .wh { display: block; font-size: 12px; }
  .wh b { font-weight: 600; }
  .pending { color: var(--warn); }
  .dash { color: var(--muted); }
  .low { color: var(--bad); font-weight: 600; }
  .soldout { color: var(--bad); font-size: 12px; }
  .badge { display: inline-block; margin-top: 3px; padding: 1px 7px; border-radius: 999px;
           font-size: 11px; font-weight: 600; white-space: nowrap;
           color: var(--warn); border: 1px solid var(--warn); }
  .up { color: var(--good); } .down { color: var(--bad); }
</style>
</head>
<body>
<div class="wrap">
  <h1>Restock review — top {{ products|length }} by last-7-day sales</h1>
  <div class="sub">{{ generated }} · {{ source }}</div>

  <div class="cards">
    <div class="card"><div class="k">Products</div><div class="v">{{ products|length }}</div></div>
    <div class="card"><div class="k">Sold in last 7d</div><div class="v">{{ active }}</div></div>
    <div class="card"><div class="k">Matching filter</div><div class="v">{{ total_available }}</div></div>
    <div class="card"><div class="k">Cover under 14d</div><div class="v">{{ low_cover }}</div></div>
    <div class="card"><div class="k">Pending locks</div><div class="v">{{ pending_locks }}</div></div>
    <div class="card"><div class="k">Actions</div><div class="v">{{ decisions|length }}</div></div>
  </div>

  <div class="panel">
    <h2>Recommended actions{% if decisions %} — {{ decisions|length }} across {{ action_products }} products{% endif %}</h2>
    {% if decisions %}
    <div class="scroll"><table>
      <thead><tr>
        <th>SKU</th><th>Description</th><th>Action</th><th>From</th><th>To</th>
        <th class="num">Order Qty</th><th class="num">Cases</th><th>Against</th>
        <th class="num">Source</th><th class="num">Unfilled</th>
        <th class="num">Cover</th><th class="num">Required</th><th>Why</th>
      </tr></thead>
      <tbody>
      {% for d in decisions %}
        <tr>
          <td class="sku">{{ d.sku }}</td>
          <td><span class="desc">{{ d.description }}</span></td>
          <td>{{ d.action }}</td>
          <td>{{ d.from_warehouse or '' }}</td>
          <td>{{ d.to_warehouse or '' }}</td>
          <td class="num"><b>{{ fmt(d.quantity) }}</b></td>
          <td class="num">{{ d.cases }}</td>
          <td>{{ d.source_pool }}{% if d.needs_review %} <span class="soldout">check</span>{% endif %}</td>
          <td class="num">{{ d.locked }}</td>
          <td class="num {% if d.unfilled %}low{% endif %}">{{ d.unfilled }}</td>
          <td class="num low">{{ d.cover }}</td>
          <td class="num">{{ d.required }}</td>
          <td style="white-space:normal">{{ d.reason }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table></div>
    {% else %}
    <p class="empty">No decision rules are configured yet — the playbook hasn't been
    applied. The table below is the washed data those rules will read.</p>
    {% endif %}
  </div>

  <div class="panel">
    <h2>Top sellers</h2>
    <div class="scroll"><table>
      <thead><tr>
        <th class="num">#</th><th></th><th>Product</th><th>Category</th>
        <th class="num">7d</th><th class="num">30d</th><th class="num">Cover</th>
        <th>Stockout</th><th>Retail saleable</th><th>Incoming</th>
        <th>Wholesale saleable</th><th>Locked</th>
      </tr></thead>
      <tbody>
      {% for p in products %}
        <tr>
          <td class="num">{{ loop.index }}</td>
          <td>{% if p.thumb %}<img class="thumb" src="{{ p.thumb }}" alt="" loading="lazy">{% endif %}</td>
          <td>
            <span class="sku">{{ p.sku }}</span>
            <span class="desc">{{ p.name }}</span>
            {% if p.soldout %}<span class="soldout">sold out: {{ p.soldout }}</span>{% endif %}
            {% if p.shortfalls %}<span class="badge">{{ p.shortfalls }}</span>{% endif %}
          </td>
          <td>{{ p.category }}</td>
          <td class="num">{{ fmt(p.sales_past_7d) }}<br><span class="dash">{{ p.avg7 }}/d</span></td>
          <td class="num">{{ fmt(p.sales_past_30d) }} {{ p.trend }}</td>
          <td class="num {% if p.low_cover %}low{% endif %}">{{ p.cover }}</td>
          <td>{{ p.stockout_date_7d or '—' }}</td>
          <td>{{ wh_cell(p.by_wh('retail_saleable')) }}</td>
          <td>{{ wh_cell(p.by_wh('incoming')) }}</td>
          <td>{{ wh_cell(p.by_wh('wholesale_saleable')) }}</td>
          <td>{{ wh_cell(p.locked_cells) }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table></div>
  </div>
</div>
</body>
</html>
"""


class _View:
    """Presentation wrapper so the template stays free of formatting logic."""

    def __init__(self, product: ProductRow, decisions: Sequence[Decision] = ()):
        self._p = product
        self.sku = product.sku
        self.name = product.name
        self.category = product.category
        self.sales_past_7d = product.sales_past_7d
        self.sales_past_30d = product.sales_past_30d
        self.stockout_date_7d = product.stockout_date_7d
        self.thumb = thumbnail_url(product.image_path)
        self.soldout = ", ".join(sorted(product.soldout_warehouses))
        self.avg7 = f"{product.avg_daily_7d:,.0f}"
        # Ties the ranked row back to its action rows, e.g. "NJ(Heller) +480 · CA +816".
        self.shortfalls = " · ".join(
            f"{d.to_warehouse} +{_fmt(d.quantity)}"
            for d in decisions
            if d.to_warehouse and d.quantity
        )
        cover = product.days_cover_7d
        self.cover = "—" if cover is None else f"{cover:,.1f}"
        self.low_cover = cover is not None and cover < 14
        # The grid marks a 7-day run rate that outpaces the 30-day one; same idea.
        weekly_vs_month = product.sales_past_7d * 4
        self.trend = Markup("")
        if product.sales_past_30d:
            if weekly_vs_month > product.sales_past_30d:
                self.trend = Markup('<span class="up">&#9650;</span>')
            elif weekly_vs_month < product.sales_past_30d:
                self.trend = Markup('<span class="down">&#9660;</span>')

    def by_wh(self, attr: str) -> list[tuple[str, float, float]]:
        out = []
        for name, stock in self._p.warehouses.items():
            if attr == "incoming":
                value = stock.retail_wait_receive + stock.transfer_wait_receive
            else:
                value = getattr(stock, attr)
            if value:
                out.append((name, value, 0.0))
        return out

    @property
    def locked_cells(self) -> list[tuple[str, float, float]]:
        out = []
        for name, stock in self._p.warehouses.items():
            approved = stock.locked_total
            pending = stock.locked_total_incl_pending - approved
            if approved or pending:
                out.append((name, approved, pending))
        return out


class _DecisionView:
    """Presentation wrapper for one decision row."""

    def __init__(self, decision: Decision, descriptions: dict[str, str]):
        self.sku = decision.sku
        self.action = decision.action
        self.reason = decision.reason
        self.quantity = decision.quantity
        self.from_warehouse = decision.from_warehouse
        self.source_pool = decision.source_pool or ""
        self.needs_review = decision.needs_review
        self.to_warehouse = decision.to_warehouse
        self.description = descriptions.get(decision.product_id, "")
        self.cases = "" if decision.quantity_cases is None else f"{decision.quantity_cases:,}"
        # Rule-specific; a lock or transfer rule leaves these unset.
        cover = decision.details.get("cover_days")
        required = decision.details.get("required_days")
        locked = decision.details.get("source_available")
        unfilled = decision.details.get("unfilled") or 0
        self.cover = "" if cover is None else f"{cover:,.1f}"
        self.required = "" if required is None else f"{required:,.0f}"
        self.locked = "" if locked is None else f"{locked:,.0f}"
        # Only meaningful when locked stock capped the transfer below the gap.
        self.unfilled = f"{unfilled:,.0f}" if unfilled else ""


def _fmt(value: Optional[float]) -> str:
    if value is None:
        return ""
    return f"{value:,.0f}"


def _wh_cell(entries: Sequence[tuple[str, float, float]]) -> Markup:
    """One warehouse per line, pending-approval locks in parentheses — the same
    shape the portal's grid uses, so the numbers read the way the team expects."""
    if not entries:
        return Markup('<span class="dash">&mdash;</span>')
    parts = []
    for name, value, pending in entries:
        pending_html = (
            Markup(' <span class="pending">(+{})</span>').format(_fmt(pending))
            if pending
            else ""
        )
        parts.append(
            Markup('<span class="wh">{} <b>{}</b>{}</span>').format(
                name, _fmt(value), pending_html
            )
        )
    return Markup("").join(parts)


def write_html(
    path: Path,
    products: Sequence[ProductRow],
    decisions: Sequence[Decision],
    *,
    source: str,
    total_available: int,
    active: int,
) -> Path:
    env = Environment(autoescape=True)
    env.filters["fmt"] = _fmt
    template = env.from_string(_TEMPLATE)

    by_product: dict[str, list[Decision]] = {}
    for decision in decisions:
        by_product.setdefault(decision.product_id, []).append(decision)

    views = [_View(p, by_product.get(p.product_id, [])) for p in products]
    # Biggest gaps first — the order someone works the list in.
    decision_views = [
        _DecisionView(d, {p.product_id: p.name for p in products})
        for d in sorted(decisions, key=lambda d: -(d.quantity or 0))
    ]
    html = template.render(
        generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
        source=source,
        products=views,
        decisions=decision_views,
        action_products=len(by_product),
        active=active,
        total_available=total_available,
        low_cover=sum(1 for v in views if v.low_cover),
        pending_locks=sum(
            1
            for p in products
            if p.total_locked_incl_pending > p.total_locked
        ),
        fmt=_fmt,
        wh_cell=_wh_cell,
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
