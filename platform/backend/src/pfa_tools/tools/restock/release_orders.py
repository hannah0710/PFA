"""Which lock stock orders a release comes out of.

Releasing is done per order: search the 货号 on online-manage, open each
LockStock order holding it, and release from the lines that still have lock
left — locked qty − transfer qty — preferring the earliest orders. This does
the same for every release on the list:

1. for each 货号 with a release: OrderPaged with the online-manage page's own
   filter, `sku` = the 货号, trade type LockStock — in MY TRADING and in
   MY SALES;
2. each order's lines once (`orderSubSelect`, what the page's row expander
   calls). What a line still holds = 总数量 − 已调拨 − 已发货 − 退货
   (quantityTotal − quantityTransfer − quantityShipped − quantityReturn; the
   line's own quantityLock is always empty). Checked on 10-09: summed per
   product and warehouse, the on-hand lines never exceed the warehouse's
   locked stock (1,093 of 1,093). A line with isExpectedLock holds in-transit
   stock instead, so a release of expected locks takes only those lines and a
   release of on-hand locks only the others;
3. per release (product + warehouse): the orders at that warehouse, oldest
   first, each giving up to its releasable quantity, until the release is
   covered. Several releases of one product at one warehouse share the same
   orders. A release the orders can't cover says how much is short.

Raw shape, saved to raw/release_orders.json:

    {"pulled_at": ..., "codes": {货号: {"orders": [ids], "queries": [...]}},
     "orders": {id: <OrderPaged row>}, "lines": {id: [<orderSubSelect rows>]}}
"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa.endpoints import BIZ_HOST
from pfa_tools.integrations.pfa.ids import CORP_MS, CORP_MT
from pfa_tools.tools.restock.models import Decision
from pfa_tools.tools.restock.pending import (
    ORDER_MANAGE_FOR_ONLINE,
    TRADE_LOCK_STOCK,
    WAREHOUSE_CODE,
    _paged,
)

ORDER_SUB_SELECT = f"{BIZ_HOST}/Orders/orderSubSelect"
RELEASE_LOCK = "RELEASE_LOCK"
FILE = "release_orders.json"

#: Orders that hold nothing any more.
_DEAD_STATUSES = {-5, -1, 0, 5}


# --- pull -------------------------------------------------------------------------


def _lines(client, order: dict) -> list[dict]:
    """An order's lines as the page's row expander gets them."""
    body = {"id": order["id"], "number": order.get("number") or ""}
    try:
        rows = client._unwrap(client._post(ORDER_SUB_SELECT, body))
    except Exception as exc:
        if getattr(exc, "is_auth_error", False):
            raise
        rows = client._unwrap(client._request("POST", ORDER_SUB_SELECT, json=body))
    if isinstance(rows, dict):
        rows = rows.get("rows") or rows.get("subs") or []
    return list(rows or [])


def fetch(
    client,
    raw_dir: Path,
    codes: Sequence[str],
    log: Callable[[str], None] = lambda m: None,
    concurrency: int = 6,
) -> dict:
    """LockStock orders holding each 货号, with their lines; saved."""
    model = client._unwrap(client._get(ORDER_MANAGE_FOR_ONLINE)) or {}
    base = dict(model.get("filter") or {})
    # Both companies, explicitly (the login company is one of them).
    corps = [("MY TRADING", {"corpId": CORP_MT}), ("MY SALES", {"corpId": CORP_MS})]
    codes = sorted({c for c in codes if c})

    def search(code: str) -> tuple[str, list[dict], list[dict]]:
        found: dict[str, dict] = {}
        queries = []
        for label, override in corps:
            filter_ = {**base, **override, "sku": code, "tradeTypes": [TRADE_LOCK_STOCK], "statuses": []}
            try:
                rows = _paged(client, filter_)
            except Exception as exc:
                if getattr(exc, "is_auth_error", False):
                    raise
                queries.append({"label": label, "error": str(exc)})
                continue
            queries.append({"label": label, "count": len(rows)})
            for row in rows:
                if row.get("status") not in _DEAD_STATUSES:
                    found.setdefault(row["id"], row)
        return code, list(found.values()), queries

    by_code: dict[str, dict] = {}
    orders: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for i, (code, rows, queries) in enumerate(pool.map(search, codes), start=1):
            by_code[code] = {"orders": [r["id"] for r in rows], "queries": queries}
            for r in rows:
                orders.setdefault(r["id"], r)
            if i % 20 == 0 or i == len(codes):
                log(tr(f"查找释放对应的锁货单 {i}/{len(codes)}", f"Finding lock stock orders for releases {i}/{len(codes)}"))

    ids = list(orders)
    lines: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for i, (oid, rows) in enumerate(zip(ids, pool.map(lambda x: _lines(client, orders[x]), ids)), start=1):
            lines[oid] = rows
            if i % 20 == 0 or i == len(ids):
                log(tr(f"锁货单明细 {i}/{len(ids)}", f"Lock stock order details {i}/{len(ids)}"))

    raw = {
        "pulled_at": datetime.now().astimezone().isoformat(),
        "codes": by_code,
        "orders": orders,
        "lines": lines,
    }
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / FILE).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    log(tr(f"锁货单 {len(orders)} 张（{len(codes)} 个货号）", f"{len(orders)} lock stock orders ({len(codes)} codes)"))
    return raw


def load(raw_dir: Path) -> Optional[dict]:
    path = raw_dir / FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# --- allocate -----------------------------------------------------------------------


@dataclass
class Source:
    """Part of a release taken from one lock stock order."""

    order: str
    order_time: str  # YYYY-MM-DD
    status: str
    expected: bool  # a lock on in-transit stock
    releasable: float  # what the order line had left before this release
    take: float


@dataclass
class Plan:
    sources: list[Source] = field(default_factory=list)
    short: float = 0.0  # what no order could cover
    searched: bool = True  # False when the 货号 wasn't looked up
    #: Why no lock stock order can cover it at all (e.g. a transfer lock).
    why: str = ""


def releasable(line: dict) -> float:
    """What a lock stock order line still holds."""
    held = float(line.get("quantityTotal") or 0)
    for gone in ("quantityTransfer", "quantityShipped", "quantityReturn"):
        held -= float(line.get(gone) or 0)
    return max(0.0, held)


#: Release pool → which order lines can cover it (isExpectedLock), None = any.
_POOL_EXPECTED = {"locked-expected": True, "locked-local": False, "expected": True, "on-hand": False}


def allocate(
    decisions: Sequence[Decision],
    raw: Optional[dict],
    wholesale_of: dict[str, str],
    code_of: Callable[[Decision], str],
) -> dict[int, Plan]:
    """{id(decision): Plan} for every release decision."""
    if not raw:
        return {}
    orders = raw.get("orders") or {}
    lines = raw.get("lines") or {}
    left: dict[tuple[str, str], float] = {}  # (order id, wholesale product id) → still releasable
    plans: dict[int, Plan] = {}
    for d in decisions:
        if d.action != RELEASE_LOCK or not d.quantity:
            continue
        code = code_of(d)
        entry = (raw.get("codes") or {}).get(code)
        if entry is None:
            plans[id(d)] = Plan(short=float(d.quantity), searched=False)
            continue
        wpid = wholesale_of.get(d.product_id, "")
        if d.source_pool == "locked-transfer":
            plans[id(d)] = Plan(short=float(d.quantity), why=tr("这部分是调拨锁定，不在锁货单里",
                                                                  "This part is a transfer lock, not on a lock stock order"))
            continue
        want_expected = _POOL_EXPECTED.get(d.source_pool or "")
        candidates = []
        for oid in entry.get("orders") or []:
            o = orders.get(oid) or {}
            if WAREHOUSE_CODE.get(str(o.get("warehouseName") or "").strip()) != (d.from_warehouse or ""):
                continue
            mine = [
                line for line in lines.get(oid) or []
                if (wpid and line.get("productId") == wpid)
                or str(line.get("number") or "").strip().upper() == code.upper()
            ]
            for expected in (False, True):
                if want_expected is not None and expected != want_expected:
                    continue
                part = [line for line in mine if bool(line.get("isExpectedLock")) == expected]
                if not part:
                    continue
                key = (oid, wpid or code, expected)
                if key not in left:  # the same product on several lines of one order: summed
                    left[key] = sum(releasable(line) for line in part)
                candidates.append((str(o.get("orderTime") or o.get("createTime") or ""), o, key))
        # Oldest order first; on the same order, on-hand before in-transit.
        candidates.sort(key=lambda c: (c[0], str(c[1].get("number") or ""), c[2][2]))
        need = float(d.quantity)
        plan = Plan()
        for when, o, key in candidates:
            if need <= 0:
                break
            have = left.get(key, 0.0)
            if have <= 0:
                continue
            take = min(have, need)
            left[key] = have - take
            need -= take
            plan.sources.append(Source(
                order=str(o.get("number") or ""), order_time=when[:10],
                status=str(o.get("statusName") or o.get("status") or ""), expected=key[2],
                releasable=have, take=take,
            ))
        plan.short = max(0.0, need)
        plans[id(d)] = plan
    return plans


def describe(plan: Plan) -> str:
    """'释放订单：#59001（09-01）240 件；#59050（09-12）120 件'."""
    head = tr("释放订单：", "Release orders: ")
    if not plan.searched:
        return head + tr("这个货号还没查锁货单（点「查找释放订单」）",
                         "this code's lock stock orders aren't looked up yet (click \"Find release orders\")")
    if plan.why:
        return head + plan.why
    parts = [
        tr(f"#{s.order}（{s.order_time[5:]}{'，期货' if s.expected else ''}）{s.take:,.0f} 件",
           f"#{s.order} ({s.order_time[5:]}{', expected' if s.expected else ''}) {s.take:,.0f} pcs")
        for s in plan.sources
    ]
    text = head + (tr("；", "; ").join(parts) if parts else tr("没有找到还有可释放锁定的锁货单",
                                                              "no lock stock order with releasable locks found"))
    if plan.sources and plan.short > 0:
        text += tr(f"；还差 {plan.short:,.0f} 件没有对应的锁货单", f"; {plan.short:,.0f} pcs have no lock stock order")
    return text
