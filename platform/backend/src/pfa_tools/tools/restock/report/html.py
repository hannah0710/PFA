"""A self-contained HTML review page for a run."""

from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from jinja2 import Environment
from markupsafe import Markup

from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.products import display_code
from pfa_tools.tools.restock.report.labels import (
    basis_zh,
    blocked_reason_zh,
    chinese_action,
    cross_region_notes_zh,
    hint_region_zh,
    hint_text_zh,
    hint_type_zh,
    status_zh,
    listing_alert_text_zh,
    listing_alert_zh,
    px_reason_zh,
)
from pfa_tools.tools.restock.rules.lock_cover import ListingAlert
from pfa_tools.tools.restock.rules.release import ReleaseHint
from pfa_tools.tools.restock.rules.priority import (
    P0,
    P1,
    RANK,
    RegionPriority,
    attention_rows,
    index_by_product_region,
    priority_for_decision,
)

#: Tiers shown on the Recommended actions panel by default — P2 (and the rare
#: PX that still reaches this sheet; see rules/priority.py) are worth doing
#: but not urgent, and a long tail of them drowns out the P0/P1 rows someone
#: actually needs to act on today. "Show all" reveals the rest in place.
_DEFAULT_ACTION_TIERS = {P0, P1}
from pfa_tools.tools.restock.wash import thumbnail_url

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
  .tier { display: inline-block; padding: 1px 8px; border-radius: 6px; font-size: 12px;
          font-weight: 700; white-space: nowrap; }
  .tier-P0 { background: var(--bad); color: #fff; }
  .tier-P1 { background: var(--warn); color: #1a1a1a; }
  .tier-P2 { background: transparent; color: var(--muted); border: 1px solid var(--line); }
  .tier-PX { background: #7c3aed; color: #fff; }
  .panel h2.with-toggle { display: flex; align-items: center; justify-content: space-between;
                           gap: 12px; }
  .btn-toggle { flex: none; font: inherit; font-size: 12px; font-weight: 700; cursor: pointer;
                padding: 5px 12px; border-radius: 999px; border: 1px solid var(--line);
                background: var(--panel); color: var(--accent); white-space: nowrap; }
  .btn-toggle:hover { border-color: var(--accent); }
  .listing { color: var(--warn); font-weight: 600; }
  tr.is-extra { display: none; }
  .panel.show-all tr.is-extra { display: table-row; }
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
    <div class="card"><div class="k">Attention</div><div class="v">{{ attention|length }}</div></div>
    <div class="card"><div class="k">Listing 调整</div><div class="v">{{ listing|length }}</div></div>
    <div class="card"><div class="k">提示</div><div class="v">{{ hints|length }}</div></div>
  </div>

  <div class="panel">
    <h2{% if decisions %} class="with-toggle"{% endif %}>
      <span>Recommended actions{% if decisions %} — {{ decisions|length }} across {{ action_products }} products{% if hidden_action_count %} · showing {{ shown_action_count }} P0/P1{% endif %}{% endif %}</span>
      {% if hidden_action_count %}
      <button type="button" class="btn-toggle"
              data-show-all="Show all ({{ decisions|length }})"
              data-filtered="Show P0/P1 only ({{ shown_action_count }})"
              onclick="var p=this.closest('.panel'); var all=p.classList.toggle('show-all');
                       this.textContent = all ? this.dataset.filtered : this.dataset.showAll;">Show all ({{ decisions|length }})</button>
      {% endif %}
    </h2>
    {% if decisions %}
    <div class="scroll"><table>
      <thead><tr>
        <th>货号</th><th>Description</th><th>Action</th><th>操作类型</th><th>Priority</th><th class="num">Sales Rank</th><th>状态</th><th>From</th><th>To</th>
        <th class="num">Order Qty</th><th class="num">Cases</th><th>Against</th>
        <th class="num">Source</th><th class="num">Unfilled</th>
        <th class="num">Cover</th><th class="num">Required</th><th>直播提示</th><th>Why</th>
      </tr></thead>
      <tbody>
      {% for d in decisions %}
        <tr{% if not d.is_default_shown %} class="is-extra"{% endif %}>
          <td class="sku">{{ d.sku }}</td>
          <td><span class="desc">{{ d.description }}</span></td>
          <td>{{ d.action }}</td>
          <td>{{ d.zh }}</td>
          <td>{{ tier(d.priority) }}</td>
          <td class="num">{{ fmt(d.sales_rank) }}</td>
          <td>{{ d.status }}{% if d.basis %}<br><span class="dash">{{ d.basis }}</span>{% endif %}</td>
          <td>{{ d.from_warehouse or '' }}</td>
          <td>{{ d.to_warehouse or '' }}</td>
          <td class="num"><b>{{ fmt(d.quantity) }}</b></td>
          <td class="num">{{ d.cases }}</td>
          <td>{{ d.source_pool }}{% if d.needs_review %} <span class="soldout">check</span>{% endif %}</td>
          <td class="num">{{ d.locked }}</td>
          <td class="num {% if d.unfilled %}low{% endif %}">{{ d.unfilled }}</td>
          <td class="num low">{{ d.cover }}</td>
          <td class="num">{{ d.required }}</td>
          <td style="white-space:normal">{% if d.listing %}<span class="listing">{{ d.listing }}</span>{% endif %}</td>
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
    <h2>Attention{% if attention %} — {{ attention|length }} gap{{ 's' if attention|length != 1 else '' }} blocked or PX{% endif %}</h2>
    {% if attention %}
    <div class="scroll"><table>
      <thead><tr>
        <th>货号</th><th>Description</th><th>Region</th><th>Type</th><th>Priority</th>
        <th class="num">Sales Rank</th>
        <th class="num">Gap (pcs)</th><th class="num">Gap (cases)</th>
        <th class="num">Cover</th><th>Reason</th><th>Rule</th>
      </tr></thead>
      <tbody>
      {% for a in attention %}
        <tr>
          <td class="sku">{{ a.sku }}</td>
          <td><span class="desc">{{ a.description }}</span></td>
          <td>{{ a.region }}</td>
          <td>{{ a.type }}</td>
          <td>{{ tier(a.priority) }}</td>
          <td class="num">{{ fmt(a.sales_rank) }}</td>
          <td class="num">{{ fmt(a.gap) }}</td>
          <td class="num">{{ fmt(a.gap_cases) }}</td>
          <td class="num">{{ a.cover_days }}</td>
          <td style="white-space:normal">{{ a.reason }}</td>
          <td>{{ a.rule_id }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table></div>
    {% else %}
    <p class="empty">Nothing to flag — every real gap produced a decision, and none of them were PX.</p>
    {% endif %}
  </div>

  <div class="panel">
    <h2>Listing 调整{% if listing %} — {{ listing|length }} product{{ 's' if listing|length != 1 else '' }} will run out before late stock lands{% endif %}</h2>
    {% if listing %}
    <div class="scroll"><table>
      <thead><tr>
        <th>货号</th><th>Description</th><th class="num">Sales Rank</th><th>Region</th><th>From</th>
        <th class="num">Cover</th><th>预计断货日</th><th>期货到货日</th>
        <th class="num">断货天数</th><th class="num">锁定 (pcs)</th><th class="num">Cases</th>
        <th>直播提示</th>
      </tr></thead>
      <tbody>
      {% for a in listing %}
        <tr>
          <td class="sku">{{ a.sku }}</td>
          <td><span class="desc">{{ a.description }}</span></td>
          <td class="num">{{ fmt(a.sales_rank) }}</td>
          <td>{{ a.region }}</td>
          <td>{{ a.warehouses }}</td>
          <td class="num low">{{ a.cover }}</td>
          <td>{{ a.stockout_date }}</td>
          <td>{{ a.arrival_date }}</td>
          <td class="num low">{{ a.gap }}</td>
          <td class="num">{{ fmt(a.quantity) }}</td>
          <td class="num">{{ fmt(a.cases) }}</td>
          <td style="white-space:normal"><span class="listing">{{ a.text }}</span></td>
        </tr>
      {% endfor %}
      </tbody>
    </table></div>
    {% else %}
    <p class="empty">No lock leans on a late shipment — no listing to adjust.</p>
    {% endif %}
  </div>

  <div class="panel">
    <h2>提示{% if hints %} — {{ hints|length }} 条需要人工处理（增加生产单 / 疑似下架）{% endif %}</h2>
    {% if hints %}
    <div class="scroll"><table>
      <thead><tr>
        <th>类型</th><th>货号</th><th>Description</th><th class="num">Sales Rank</th><th>Region</th>
        <th class="num">已锁定</th><th class="num">建议释放</th><th>提示</th>
      </tr></thead>
      <tbody>
      {% for h in hints %}
        <tr>
          <td><span class="listing">{{ h.type }}</span></td>
          <td class="sku">{{ h.sku }}</td>
          <td><span class="desc">{{ h.description }}</span></td>
          <td class="num">{{ fmt(h.sales_rank) }}</td>
          <td>{{ h.region }}</td>
          <td class="num">{{ fmt(h.locked) }}</td>
          <td class="num">{{ fmt(h.suggested_release) }}</td>
          <td style="white-space:normal">{{ h.text }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table></div>
    {% else %}
    <p class="empty">Nothing to flag.</p>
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
            <span class="sku">{{ p.sku }}</span>{% if p.retail_sku != p.sku %}<span class="desc">{{ p.retail_sku }}</span>{% endif %}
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
        self.retail_sku = product.sku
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

    def __init__(
        self,
        decision: Decision,
        descriptions: dict[str, str],
        priority: str = "",
        product: Optional[ProductRow] = None,
    ):
        self.sku = decision.sku
        self.action = decision.action
        self.zh = chinese_action(decision)
        self.status = status_zh(product) if product else ""
        self.basis = basis_zh(product) if product else ""
        self.reason = decision.reason
        self.quantity = decision.quantity
        self.from_warehouse = decision.from_warehouse
        self.source_pool = decision.source_pool or ""
        self.needs_review = decision.needs_review
        self.listing = listing_alert_zh(decision)
        self.to_warehouse = decision.to_warehouse
        self.description = descriptions.get(decision.product_id, "")
        self.cases = "" if decision.quantity_cases is None else f"{decision.quantity_cases:,}"
        # A viable decision can still be PX (see rules/priority.py) — cli.py
        # filters those to Attention before calling `write_html`, so in the
        # real report this is only ever P0/P1/P2/"" (unmapped region). Not
        # guaranteed by this class itself if a caller skips that filtering.
        self.priority = priority
        #: Whether this row is visible before "Show all" is clicked — see
        #: `_DEFAULT_ACTION_TIERS`.
        self.is_default_shown = priority in _DEFAULT_ACTION_TIERS
        #: 1-based rank by last-7-day sales — same numbering as the Top
        #: Sellers panel's `#` column.
        self.sales_rank = decision.sales_rank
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


class _AttentionView:
    """One blocked side (transfer or lock) of a `RegionPriority` — the same
    rows the xlsx Attention sheet lists, one per blocked side."""

    def __init__(self, sku: str, description: str, region: str, kind: str, priority: str,
                 gap: float, gap_cases: int, cover_days: float, reason: str, rule_id: str,
                 sales_rank: Optional[int] = None):
        self.sku = sku
        self.description = description
        self.region = region
        self.type = kind
        self.priority = priority
        self.sales_rank = sales_rank
        self.gap = gap
        self.gap_cases = gap_cases
        self.cover_days = "" if cover_days is None else f"{cover_days:,.1f}"
        self.reason = reason
        self.rule_id = rule_id


class _HintView:
    def __init__(self, hint: ReleaseHint, descriptions: dict[str, str]):
        self.type = hint_type_zh(hint)
        self.sku = hint.sku
        self.description = descriptions.get(hint.product_id, "")
        self.sales_rank = hint.sales_rank
        self.region = hint_region_zh(hint)
        self.locked = hint.locked
        self.suggested_release = hint.suggested_release
        self.text = hint_text_zh(hint)


class _ListingView:
    """One `ListingAlert` row, formatted."""

    def __init__(self, alert: ListingAlert, descriptions: dict[str, str]):
        self.sku = alert.sku
        self.description = descriptions.get(alert.product_id, "")
        self.sales_rank = alert.sales_rank
        self.region = alert.region
        self.warehouses = ", ".join(alert.warehouses)
        self.cover = f"{alert.cover_days:,.1f}"
        self.stockout_date = alert.stockout_date
        self.arrival_date = alert.arrival_date
        self.gap = f"{alert.stockout_gap_days:,.0f}"
        self.quantity = alert.quantity
        self.cases = alert.cases
        self.text = listing_alert_text_zh(alert)


def _attention_views(
    priorities: Sequence[RegionPriority],
    descriptions: dict[str, str],
    notes: Optional[dict[tuple[str, str], str]] = None,
) -> list[_AttentionView]:
    rows: list[_AttentionView] = []
    for rp in attention_rows(priorities):
        description = descriptions.get(rp.product_id, "")
        note = (notes or {}).get((rp.product_id, rp.region))
        if rp.transfer_needs_attention:
            assessment = rp.transfer_assessment
            reason = (
                blocked_reason_zh(assessment.blocked_reason)
                if not assessment.viable
                else px_reason_zh(assessment.moving_cases)
            )
            rows.append(
                _AttentionView(
                    rp.sku, description, rp.region, "Transfer", rp.transfer_priority,
                    assessment.shortfall, assessment.need_cases,
                    assessment.cover_days,
                    f"{reason}；{note}" if note else reason,
                    "R1-retail-cover",
                    rp.sales_rank,
                )
            )
        if rp.lock_needs_attention:
            assessment = rp.lock_assessment
            reason = (
                blocked_reason_zh(assessment.blocked_reason)
                if not assessment.viable
                else px_reason_zh(assessment.locking_cases)
            )
            rows.append(
                _AttentionView(
                    rp.sku, description, rp.region, "Lock", rp.lock_priority,
                    assessment.gap, assessment.need_cases,
                    assessment.cover_days,
                    f"{reason}；{note}" if note else reason,
                    "R2-lock-cover",
                    rp.sales_rank,
                )
            )
    # Most urgent first, biggest gap first within a tier — same order as Actions.
    rows.sort(key=lambda a: (RANK[a.priority], -(a.gap or 0)))
    return rows


def _tier(priority: str) -> Markup:
    if not priority:
        return Markup("")
    return Markup('<span class="tier tier-{0}">{0}</span>').format(priority)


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
    priorities: Sequence[RegionPriority] = (),
    listing: Sequence[ListingAlert] = (),
    hints: Sequence[ReleaseHint] = (),
    codes: Optional[dict] = None,
) -> Path:
    env = Environment(autoescape=True)
    env.filters["fmt"] = _fmt
    template = env.from_string(_TEMPLATE)

    by_product: dict[str, list[Decision]] = {}
    for decision in decisions:
        by_product.setdefault(decision.product_id, []).append(decision)

    priority_index = index_by_product_region(priorities)
    descriptions = {p.product_id: p.name for p in products}
    by_id = {p.product_id: p for p in products}

    views = [_View(p, by_product.get(p.product_id, [])) for p in products]
    # Most urgent first (P0, then P1, then P2), biggest gap first within a
    # tier — the order someone works the list in, matching the xlsx.
    decision_views = [
        _DecisionView(
            d, descriptions, priority_for_decision(d, priority_index), by_id.get(d.product_id)
        )
        for d in sorted(
            decisions,
            key=lambda d: (
                RANK[priority_for_decision(d, priority_index)],
                -(d.quantity or 0),
            ),
        )
    ]
    attention_views = _attention_views(
        priorities, descriptions, cross_region_notes_zh(decisions)
    )
    shown_action_count = sum(1 for d in decision_views if d.is_default_shown)
    listing_views = [_ListingView(a, descriptions) for a in listing]
    hint_views = [_HintView(h, descriptions) for h in hints]
    # People work in 货号 (the wholesale number), not the retail SKU.
    for view in [*views, *decision_views, *attention_views, *listing_views, *hint_views]:
        view.sku = display_code(view.sku, codes)
    html = template.render(
        generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
        source=source,
        products=views,
        decisions=decision_views,
        attention=attention_views,
        listing=listing_views,
        hints=hint_views,
        action_products=len(by_product),
        shown_action_count=shown_action_count,
        hidden_action_count=len(decision_views) - shown_action_count,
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
        tier=_tier,
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
