"""One run, start to finish — shared by the CLI and the web UI.

`fetch` logs in and pulls everything a run needs into a raw/ folder; `load`
reads such a folder back; `compute` turns it into decisions under a given
`Settings`. Nothing here prints: notes for a person are collected on the
result, and progress goes through a `log` callback.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock import clearance, config, history, orders, pending, same_product, units, velocity
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.products import attach as attach_master
from pfa_tools.tools.restock.products import item_code, parse_products
from pfa_tools.tools.restock.products import slim as slim_products
from pfa_tools.tools.restock.rank import active_count, top_n
from pfa_tools.tools.restock.report.workbook import build_manifest
from pfa_tools.tools.restock.rules import engine, lock_cover, release
from pfa_tools.tools.restock.rules.cross_region import CrossRegionRule, Lane, with_aliases
from pfa_tools.tools.restock.rules.lock_cover import LockCoverRule, LockRegion
from pfa_tools.tools.restock.rules.priority import (
    PX,
    Tiers,
    assess_priorities,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
    priority_for_decision,
)
from pfa_tools.tools.restock.rules.release import ReleaseRule
from pfa_tools.tools.restock.rules.retail_cover import CoverTarget, RetailCoverRule
from pfa_tools.tools.restock.rules.retail_cover import blocked_summary as retail_blocked_summary
from pfa_tools.tools.restock.settings import Settings, origins
from pfa_tools.tools.restock.wash import (
    exclude_jewelry,
    is_jewelry_row,
    warehouse_names,
    wash_rows,
)

Log = Callable[[str], None]


def _quiet(_: str) -> None:
    pass


# --- settings → rules --------------------------------------------------------


@dataclass
class Ruleset:
    """Rule instances and thresholds built from one Settings."""

    settings: Settings
    retail: RetailCoverRule
    lock: LockCoverRule
    release: ReleaseRule
    cross: CrossRegionRule
    tiers: Tiers
    thresholds: velocity.Thresholds
    regions: tuple[LockRegion, ...]

    @property
    def rules(self) -> list:
        return [self.retail, self.lock, self.release, self.cross]


def build_rules(s: Settings) -> Ruleset:
    nj, ca = s.nj_share, s.ca_share
    targets = (
        CoverTarget("NJ(Heller)", s.heller_cover_days, nj, sources=("NJ(Heller)", "NJ(Ethel)")),
        CoverTarget("CA", s.ca_cover_days, ca),
    )
    regions = (
        LockRegion("NJ", nj, ("NJ(Heller)", "NJ(Ethel)")),
        LockRegion("CA", ca, ("CA",)),
    )
    lanes = (
        Lane("美东调美西", "NJ", "CA", with_aliases(origins(s.east_west_origins)),
             s.east_west_source_keep_days, s.east_west_fill_days, s.east_west_dest_short_days),
        Lane("美西调美东", "CA", "NJ", with_aliases(origins(s.west_east_origins)),
             s.west_east_source_keep_days, s.west_east_fill_days, s.west_east_dest_short_days),
    )
    retail = RetailCoverRule(targets, s.min_region_daily_sales)
    lock = LockCoverRule(
        regions, s.lock_cover_days, s.min_region_daily_sales,
        bridge_days={"NJ": s.heller_cover_days, "CA": s.ca_cover_days},
    )
    cross = CrossRegionRule(regions, s.cross_top_n, lanes, retail_rule=retail, lock_rule=lock)
    rel = ReleaseRule(
        regions,
        wholesale_out_keep_days=s.release_wholesale_out_keep_days,
        trigger_days=s.release_trigger_days,
        keep_days=s.release_keep_days,
        retail_rule=retail,
        cross_rule=cross,
    )
    return Ruleset(
        settings=s,
        retail=retail,
        lock=lock,
        release=rel,
        cross=cross,
        tiers=Tiers(s.transfer_p0_days, s.transfer_p1_days, s.lock_p0_days, s.lock_p1_days, s.px_supply_days),
        thresholds=velocity.Thresholds(s.delisted_ratio, s.slowing_ratio, s.surging_ratio, s.min_weekly_cases),
        regions=regions,
    )


# --- raw data ------------------------------------------------------------------


@dataclass
class RawData:
    """Everything one run reads, as the portal returned it."""

    raw_dir: Path
    rows: list[dict]
    total: int
    filter: dict
    source: str
    arrivals: dict
    master: Optional[list[dict]]
    orders: Optional[dict]
    #: Wait Auditing online orders (raw/pending.json), taken off suggestions.
    pending: Optional[dict] = None


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def load(raw_dir: Path) -> RawData:
    """A raw/ folder saved by an earlier pull."""
    path = raw_dir / "rows.json" if raw_dir.is_dir() else raw_dir
    if not path.exists():
        raise FileNotFoundError(f"No saved rows at {path}")
    raw_dir = path.parent
    payload = json.loads(path.read_text(encoding="utf-8"))
    return RawData(
        raw_dir=raw_dir,
        rows=payload.get("rows") or [],
        total=payload.get("total") or 0,
        filter=payload.get("filter") or {},
        source=f"replay of {path}",
        arrivals=_read_json(raw_dir / "arrivals.json") or {},
        master=_read_json(raw_dir / "products.json"),
        orders=_read_json(raw_dir / "orders.json"),
        pending=pending.load(raw_dir),
    )


def _prepared(rows: list[dict], master: Optional[list[dict]], ruleset: Ruleset, top: Optional[int]):
    """Washed, merged, velocity-assessed, ranked — what lookups and compute share."""
    products = exclude_jewelry(wash_rows(rows))[0]
    if master is not None:
        attach_master(products, parse_products(master))
    merged, members_of, _ = same_product.merge(products)
    velocity.apply(merged, ruleset.thresholds)
    return products, merged, members_of, top_n(merged, top)


def fetch(
    raw_dir: Path,
    token: str,
    settings: Optional[Settings] = None,
    top: Optional[int] = None,
    all_products: bool = False,
    log: Log = _quiet,
) -> RawData:
    """Pull everything a run needs on one login and save it under raw_dir.

    Raises PfaApiError / httpx.HTTPError for the main pull; the arrival,
    product-master and order lookups degrade (logged) instead of failing.
    """
    from pfa_tools.tools.restock.client import RestockClient

    ruleset = build_rules(settings or Settings())
    # A second pull the same day would overwrite the first: keep it.
    day_dir = raw_dir.parent
    archived = None
    if (raw_dir / "rows.json").exists():
        archived = history.archive(
            day_dir, history.FULL, history.raw_files(raw_dir) + [day_dir / "settings.json"]
        )
    raw_dir.mkdir(parents=True, exist_ok=True)
    with RestockClient(token) as client:
        log(tr("拉取销售补货分析主表…", "Pulling the sales restock analysis table…"))
        filter_ = client.base_filter()
        (raw_dir / "model.json").write_text(
            json.dumps(client.fetch_model(), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        if all_products or top is None:
            rows = client.fetch_all(filter_=filter_)
            total = len(rows)
        else:
            rows, total = client.fetch_top(top, filter_=filter_, skip=is_jewelry_row)
        # Saved before anything parses it: replayable offline, and an audit
        # trail for a decision someone later disputes.
        (raw_dir / "rows.json").write_text(
            json.dumps({"total": total, "filter": filter_, "rows": rows}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        arrivals = _fetch_arrivals(client, rows, top, raw_dir, ruleset, log)
        master = _fetch_products(client, raw_dir, log)
        raw_orders = _fetch_orders(client, rows, top, master, raw_dir, ruleset, log)
        raw_pending = fetch_pending(client, raw_dir, log)
    history.log(
        day_dir, history.FULL, rows=len(rows), total=total,
        pending_orders=len((raw_pending or {}).get("orders") or []), replaced=archived,
    )
    return RawData(
        raw_dir, rows, total, filter_, "biz.pfa.com live pull", arrivals, master, raw_orders, raw_pending
    )


def fetch_pending(client, raw_dir: Path, log: Log = _quiet) -> Optional[dict]:
    """Wait Auditing online orders; a failure is logged, not fatal."""
    from pfa_tools.tools.restock.client import PfaApiError

    try:
        return pending.fetch(client, raw_dir, log)
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        log(tr(f"待审核线上订单没取到：{exc}", f"Wait Auditing online orders weren't read: {exc}"))
    except Exception as exc:  # degrade: the rest of the pull is still good
        log(tr(f"待审核线上订单没取到：{exc}", f"Wait Auditing online orders weren't read: {exc}"))
    return None


def _fetch_arrivals(client, rows, top, raw_dir: Path, ruleset: Ruleset, log: Log) -> dict:
    """Delivery dates for products that might lock expected stock — only those
    short of cover at a warehouse holding expected stock."""
    from pfa_tools.tools.restock.client import PfaApiError
    import httpx

    products, _, members_of, ranked = _prepared(rows, None, ruleset, top)
    candidates = same_product.member_lookup_targets(
        lock_cover.arrival_lookup_candidates(
            ranked, warehouse_names(ranked), ruleset.regions, ruleset.lock.cover_days
        ),
        members_of,
    )
    raw: dict[str, list[dict]] = {}
    if candidates:
        log(tr(f"查询 {len(candidates)} 个商品 × 仓的期货到货日期…", f"Looking up expected arrival dates for {len(candidates)} product × warehouse pairs…"))
    by_id = {p.product_id: p for p in products}
    for product_id, warehouse in sorted(candidates):
        product = by_id[product_id]
        try:
            raw[f"{product_id}|{warehouse}"] = client.fetch_expected_arrivals(
                product_id, product.sku, product.warehouses[warehouse].warehouse_id
            )
        except (PfaApiError, httpx.HTTPError) as exc:
            # Without a date the rule falls back to on-hand, and says so.
            log(tr(f"到货查询失败：{product.sku} @ {warehouse}（{exc}）", f"Arrival lookup failed: {product.sku} @ {warehouse} ({exc})"))
    (raw_dir / "arrivals.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    return raw


def _fetch_products(client, raw_dir: Path, log: Log) -> Optional[list[dict]]:
    """The product master, for origin. A failure costs R4 only."""
    from pfa_tools.tools.restock.client import PfaApiError
    import httpx

    log(tr("拉取商品主数据（产地）…", "Pulling the product master (origins)…"))
    try:
        master = slim_products(client.fetch_products())
    except (PfaApiError, httpx.HTTPError) as exc:
        log(tr(f"商品主数据拉取失败（{exc}），本次不做异地调拨", f"Product master pull failed ({exc}); no cross-region transfers this time"))
        return None
    (raw_dir / "products.json").write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")
    return master


def _fetch_orders(client, rows, top, master, raw_dir: Path, ruleset: Ruleset, log: Log) -> Optional[dict]:
    """Unconfirmed orders for SKUs where release rule 2a could fire. A failure
    costs 2a only."""
    from pfa_tools.tools.restock.client import PfaApiError
    import httpx

    products, _, members_of, ranked = _prepared(rows, master, ruleset, top)
    candidates = release.order_lookup_candidates(
        ranked, warehouse_names(ranked), ruleset.regions,
        ruleset.release.wholesale_out_keep_days,
    )
    by_id = {p.product_id: p for p in products}
    targets: set[tuple[str, str]] = set()
    for pid, region in candidates:
        for member in members_of.get(pid) or [by_id[pid]]:
            targets.add((member.product_id, region))
    raw: dict = {"as_of": date.today().isoformat(), "dc_temu_customer_id": None,
                 "orders": {}, "details": {}, "products": {}}
    if targets:
        log(tr(f"查询 {len({p for p, _ in targets})} 个商品的未确认订单…", f"Looking up unconfirmed orders for {len({p for p, _ in targets})} products…"))
        try:
            customer = client.find_customer(config.DC_TEMU_CUSTOMER_CODE)
            raw["dc_temu_customer_id"] = customer.get("id") if customer else None
            if customer is None:
                log(tr(f"没找到 DC Temu（code {config.DC_TEMU_CUSTOMER_CODE}），改为按客户名剔除", f"DC Temu (code {config.DC_TEMU_CUSTOMER_CODE}) not found; dropping by customer name instead"))
            first = by_id[next(iter(targets))[0]]
            warehouses = [
                w for w in client.order_warehouses(first.wholesale_product_id)
                if w.get("name") in config.ORDER_WAREHOUSE_REGION
            ]
            for product_id, region in sorted(targets):
                product = by_id[product_id]
                if not product.wholesale_product_id:
                    continue
                for w in warehouses:
                    if config.ORDER_WAREHOUSE_REGION[w["name"]] != region:
                        continue
                    raw["orders"][f"{product_id}|{w['name']}"] = client.fetch_wait_auditing_orders(
                        product.wholesale_product_id, w["corpId"], w["warehouseId"]
                    )
                raw["products"][product_id] = {
                    "wholesale_product_id": product.wholesale_product_id,
                    "unit_price": product.unit_price,
                }
            as_of = date.fromisoformat(raw["as_of"])
            pending = {
                o["id"]
                for rows_ in raw["orders"].values()
                for o in rows_
                if o.get("id") and orders.needs_details(
                    o, raw, as_of, ruleset.settings.order_max_overdue_days
                )
            }
            for order_id in sorted(pending):
                raw["details"][order_id] = client.fetch_order_details(order_id)
        except (PfaApiError, httpx.HTTPError) as exc:
            log(tr(f"未确认订单查询失败（{exc}），本次跳过释放 2a", f"Unconfirmed order lookup failed ({exc}); skipping release 2a this time"))
            return None
    (raw_dir / "orders.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    return raw


# --- compute -------------------------------------------------------------------


@dataclass
class RunResult:
    settings: Settings
    raw: RawData
    ranked: list[ProductRow]
    warehouses: list[str]
    decisions: list[Decision]
    all_decisions: list[Decision]
    priorities: list
    listing: list
    hints: list
    day_mode: velocity.DayMode
    stale: Optional[tuple[int, int, str]]
    statuses: dict[str, int]
    skipped: dict[str, dict[str, int]]
    jewelry: int
    px_redirected: int
    order_verdicts: Counter
    action_tiers: Counter
    attention_tiers: Counter
    top: Optional[int] = None
    #: Retail SKU → 货号 (wholesale number), for display — see products.item_code.
    codes: dict[str, str] = field(default_factory=dict)
    #: Things a person should know about this run (data gaps, warnings).
    notes: list[str] = field(default_factory=list)
    #: What the Wait Auditing online orders took off (pending.apply).
    pending: Optional["pending.Applied"] = None
    #: The system's decisions before that deduction — the web UI lays the
    #: external requests over these, then deducts from the merged list.
    before_pending: list[Decision] = field(default_factory=list)
    #: product_id → wholesale product id (what order lines are keyed on).
    wholesale_of: dict[str, str] = field(default_factory=dict)
    #: Item + region pairs set to clearance (their system suggestions are gone).
    cleared: clearance.Clearance = field(default_factory=clearance.Clearance)

    @property
    def priority_index(self):
        return index_by_product_region(self.priorities)

    def manifest(self) -> dict:
        return build_manifest(
            products=self.ranked,
            warehouses=self.warehouses,
            total_available=self.raw.total,
            active=active_count(self.ranked),
            top_n=self.top if self.top is not None else "all (no limit)",
            jewelry_excluded=self.jewelry,
            stale_sales=self.stale,
            day_mode=self.day_mode,
            status_counts=self.statuses,
            filter_=json.dumps(self.raw.filter, sort_keys=True),
            source=self.raw.source,
            decisions=len(self.decisions),
            blocked={
                f"{rule}: {reason}": count
                for rule, reasons in self.skipped.items()
                for reason, count in sorted(reasons.items())
            },
            priority_counts={
                **{f"Actions {t}": n for t, n in self.action_tiers.items() if t},
                **{f"Attention {t}": n for t, n in self.attention_tiers.items() if t},
            },
            listing_alerts=len(self.listing),
        )


def stale_check(rows: list[dict], raw_dir: Path, share: float) -> Optional[tuple[int, int, str]]:
    """(same, compared, previous date) when sales look unrefreshed, else None.
    "Previous" is the latest dated run folder before this one's."""
    run_folder = raw_dir.resolve().parent
    this_date, out_root = run_folder.name, run_folder.parent
    candidates = sorted(
        d for d in out_root.glob("????-??-??")
        if d.name < this_date and (d / "raw" / "rows.json").exists()
    )
    if not candidates:
        return None
    previous = json.loads((candidates[-1] / "raw" / "rows.json").read_text(encoding="utf-8"))
    same, compared = velocity.stale_sales(rows, previous.get("rows") or [])
    if not velocity.looks_stale(same, compared, share):
        return None
    return same, compared, candidates[-1].name


def status_counts(products) -> dict[str, int]:
    counts = Counter(p.velocity.status for p in products if p.velocity is not None)
    return {
        s: counts[s]
        for s in (velocity.DELISTED, velocity.SLOWING, velocity.SURGING)
        if counts[s]
    }


def compute(raw: RawData, settings: Optional[Settings] = None, top: Optional[int] = None) -> RunResult:
    """Decisions for one raw pull under one Settings."""
    settings = settings or Settings()
    ruleset = build_rules(settings)
    notes: list[str] = []
    if not raw.rows:
        raise ValueError("No rows — nothing to report.")

    stale = stale_check(raw.rows, raw.raw_dir, settings.stale_share)

    products, jewelry = exclude_jewelry(wash_rows(raw.rows))
    if raw.master is not None:
        by_id, by_number = attach_master(products, parse_products(raw.master))
        unmatched = len(products) - by_id - by_number
        if unmatched:
            notes.append(tr(f"{unmatched} 个商品在商品主数据里找不到，没有产地，不做异地调拨", f"{unmatched} products aren't in the product master, so no origin and no cross-region transfer"))
    else:
        notes.append(tr("没有商品主数据（raw/products.json），本次不做异地调拨", "No product master (raw/products.json); no cross-region transfers this time"))

    # 货号 for every retail SKU, before same-product rows are merged.
    codes = {p.sku: item_code(p.sku, p.wholesale_number) for p in products}
    wholesale_of = {p.product_id: p.wholesale_product_id for p in products}
    skus = products
    products, members_of, merge_problems = same_product.merge(products)
    cleared = clearance.Clearance.of(skus, products)
    notes.extend(merge_problems)
    day_mode = velocity.apply(products, ruleset.thresholds)
    ranked = top_n(products, top)
    warehouses = warehouse_names(products)

    arrivals = same_product.merge_arrivals(
        {k: [lock_cover.parse_arrival(r) for r in v] for k, v in raw.arrivals.items()},
        members_of,
    )
    # Shipments being received or long overdue aren't lockable: flag them, and
    # take them out of each warehouse's expected stock so every rule (R2, PX,
    # release 2a, cross-region) sees only expected stock that can be locked.
    arrivals = lock_cover.mark_unreliable(arrivals, settings.expected_max_overdue_days)
    _set_aside_unreliable(products, arrivals)
    uncommitted: Optional[dict[str, float]] = None
    verdicts: Counter = Counter()
    if raw.orders is None:
        notes.append(tr("没有未确认订单数据（raw/orders.json），本次跳过释放 2a", "No unconfirmed order data (raw/orders.json); skipping release 2a this time"))
    else:
        counted, verdicts = orders.assess(raw.orders, max_overdue_days=settings.order_max_overdue_days)
        uncommitted = same_product.merge_region_totals(counted, members_of)

    rule_products, fams = units.for_rules(ranked, products)
    arrivals = units.scale_arrivals(arrivals, ranked)
    uncommitted = units.scale_totals(uncommitted, ranked)
    all_decisions = units.collapse(
        engine.run(
            rule_products, warehouses, rules=ruleset.rules,
            expected_arrivals=arrivals, uncommitted_wholesale=uncommitted,
        ),
        fams,
    )
    # Listing alerts read the late-shipment detail before expected locks at one
    # warehouse are folded into one row (the ERP allocates to shipments itself).
    listing = lock_cover.listing_alerts(all_decisions)
    all_decisions = merge_expected_locks(all_decisions)
    skipped = {
        "replenish": retail_blocked_summary(rule_products, warehouses, ruleset.retail),
        "lock": lock_cover.blocked_summary(rule_products, warehouses, arrivals, ruleset.lock),
    }
    priorities = units.dedupe_priorities(
        assess_priorities(
            rule_products, warehouses, expected_arrivals=arrivals,
            retail_rule=ruleset.retail, lock_rule=ruleset.lock, tiers=ruleset.tiers,
        ),
        fams,
    )
    index = index_by_product_region(priorities)
    decisions = [d for d in all_decisions if priority_for_decision(d, index) != PX]
    px_redirected = len(all_decisions) - len(decisions)
    decisions = same_product.split_decisions(
        decisions, members_of, lambda d: priority_for_decision(d, index)
    )
    # Item + region set to clearance in the portal: no suggestions there.
    decisions, cleared_dropped = cleared.drop(decisions)
    if cleared_dropped:
        notes.append(tr(f"{cleared_dropped} 条建议的货号在该仓已设清仓，已去掉", f"{cleared_dropped} suggestions dropped: their code is set for clearance at that warehouse"))
    priorities = cleared.keep(priorities)
    listing = cleared.keep(listing)
    # Suggestions already submitted as online orders still waiting approval.
    before_pending = decisions
    applied = pending.apply(decisions, raw.pending, wholesale_of)
    decisions = applied.decisions
    if raw.pending is None:
        notes.append(tr("没有待审核线上订单数据（raw/pending.json），本次没有扣除已下单的建议", "No Wait Auditing order data (raw/pending.json); suggestions already ordered were not deducted"))
    elif applied.reduced or applied.dropped:
        notes.append(
            tr(f"已扣除 {applied.orders} 张待审核线上订单：{applied.dropped} 条建议整条去掉，{applied.reduced} 条减少数量",
               f"{applied.orders} Wait Auditing online orders deducted: {applied.dropped} suggestions dropped, {applied.reduced} reduced")
        )
    ranks = {p.product_id: i for i, p in enumerate(ranked, start=1)}
    hints = units.dedupe_hints(
        release.release_hints(
            rule_products, warehouses, expected_arrivals=arrivals,
            uncommitted_wholesale=uncommitted, rule=ruleset.release,
        )
        + release.expected_hints(ranked, arrivals, ranks),
        fams,
    )
    hints = cleared.keep(hints)
    return RunResult(
        settings=settings,
        raw=raw,
        ranked=ranked,
        warehouses=warehouses,
        decisions=decisions,
        all_decisions=all_decisions,
        priorities=priorities,
        listing=listing,
        hints=hints,
        day_mode=day_mode,
        stale=stale,
        statuses=status_counts(ranked),
        skipped=skipped,
        jewelry=jewelry,
        px_redirected=px_redirected,
        order_verdicts=verdicts,
        action_tiers=decision_tier_counts(decisions, index),
        attention_tiers=attention_tier_counts(priorities),
        top=top,
        codes=codes,
        notes=notes,
        pending=applied,
        before_pending=before_pending,
        wholesale_of=wholesale_of,
        cleared=cleared,
    )


def _set_aside_unreliable(products: list[ProductRow], arrivals: dict) -> None:
    """Move unreliable shipments' unlocked stock out of `wholesale_expected`
    into `wholesale_expected_unreliable`, per product and warehouse."""
    for p in products:
        for name, stock in p.warehouses.items():
            bad = sum(
                a.unlocked for a in arrivals.get(f"{p.product_id}|{name}", []) if a.unreliable
            )
            if bad > 0:
                moved = min(bad, stock.wholesale_expected)
                stock.wholesale_expected -= moved
                stock.wholesale_expected_unreliable = moved


def merge_expected_locks(decisions: list[Decision]) -> list[Decision]:
    """One expected-stock lock per SKU and warehouse.

    R2 draws on-time and late shipments as separate pools; the ERP allocates a
    lock across shipments itself, so the rows are summed. A late part keeps the
    merged row's listing alert and is spelled out in the reason.
    """
    from pfa_tools.tools.restock.rules.lock_cover import ACTION as LOCK_STOCK
    from pfa_tools.tools.restock.rules.lock_cover import POOL_EXPECTED, POOL_EXPECTED_LATE

    groups: dict[tuple, list[Decision]] = {}
    order: list = []
    for d in decisions:
        if d.action == LOCK_STOCK and d.source_pool in (POOL_EXPECTED, POOL_EXPECTED_LATE):
            key = (d.product_id, d.sku, d.from_warehouse, d.to_warehouse)
            if key not in groups:
                groups[key] = []
                order.append(("group", key))
            groups[key].append(d)
        else:
            order.append(("one", d))

    out: list[Decision] = []
    for kind, item in order:
        if kind == "one":
            out.append(item)
            continue
        rows = groups[item]
        if len(rows) == 1:
            out.append(rows[0])
            continue
        late = [d for d in rows if d.listing_risk]
        first = rows[0]
        late_pcs = sum(d.quantity or 0 for d in late)
        reason = first.reason
        if late:
            reason += tr(f" — 其中晚到 {late_pcs:,.0f} 件（{late[0].arrival_date} 到）", f" — {late_pcs:,.0f} pcs of it late (lands {late[0].arrival_date})")
        tiers = [d.priority for d in rows if d.priority]
        out.append(
            first.model_copy(
                update={
                    "quantity": sum(d.quantity or 0 for d in rows),
                    "quantity_cases": sum(d.quantity_cases or 0 for d in rows),
                    "source_pool": POOL_EXPECTED,
                    "listing_risk": bool(late),
                    "arrival_date": late[0].arrival_date if late else None,
                    "needs_review": any(d.needs_review for d in rows),
                    "priority": min(tiers) if tiers else None,
                    "reason": reason,
                    "details": {
                        **first.details,
                        **(late[0].details if late else {}),
                        "source_available": sum(d.details.get("source_available", 0) for d in rows),
                    },
                }
            )
        )
    return out


def write_reports(result: RunResult, run_dir: Path) -> tuple[Path, Path]:
    from pfa_tools.tools.restock.report.html import write_html
    from pfa_tools.tools.restock.report.workbook import write_workbook

    xlsx = write_workbook(
        run_dir / "decisions.xlsx", result.ranked, result.warehouses, result.decisions,
        result.manifest(), result.priorities, result.listing, result.hints,
        codes=result.codes,
    )
    html = write_html(
        run_dir / "report.html", result.ranked, result.decisions,
        source=result.raw.source, total_available=result.raw.total,
        active=active_count(result.ranked), priorities=result.priorities,
        listing=result.listing, hints=result.hints, codes=result.codes,
    )
    return xlsx, html
