"""Online orders already submitted and still Wait Auditing — take them off.

When yesterday's suggestions were acted on, they became online orders in
MY TRADING (biz.pfa.com/order/online-manage) that wait for approval. Until
they're approved the report doesn't show them (its own wait-audit lock
columns don't cover these), so the same SKU comes back as a suggestion the
next morning. Each such order line is taken off the matching suggestion:

* matched on the wholesale product (OrderDetails lines carry the wholesale
  product id — the one a flavour family shares) and the order's warehouse;
* by what the order does: one with a destination warehouse (Booking into
  "Heller(E-commerce)" / "Vernon 2640(E-commerce)", Transfer, External WH)
  is 锁定库存转电商仓; a LockStock order is 锁货, its line's isExpectedLock
  saying whether expected or on-hand locks go first. Checked on 10-09: the
  three Wait Auditing orders (two in MY SALES, one in MY TRADING) were exactly
  that day's repeated transfer suggestions, and the report's own wait-audit
  lock columns showed none of them;
* what's left is rounded up to whole cases; a suggestion with nothing left
  is dropped. Every deduction, and every order line that matched nothing, is
  listed so a person can check it.

Raw shape, saved to raw/pending.json:

    {"pulled_at": iso, "corp_id": ..., "orders": [{<OrderPaged row>, "subs": [<lines>]}]}
"""

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa.endpoints import BIZ_HOST
from pfa_tools.integrations.pfa.ids import CORP_MT
from pfa_tools.tools.restock.models import Decision

ORDER_MANAGE_FOR_ONLINE = f"{BIZ_HOST}/Orders/OrderManageForOnline"
ORDER_PAGED = f"{BIZ_HOST}/Orders/OrderPaged"
ORDER_DETAILS = f"{BIZ_HOST}/Orders/OrderDetails"

STATUS_WAIT_AUDIT = 10

#: enums.orderTradeType in the portal bundle.
TRADE_TRANSFER = 2
TRADE_LOCK_STOCK = 3
TRADE_BOOKING = 4
TRADE_TRANSFER_EXTERNAL_WH = 5

REPLENISH_RETAIL = "REPLENISH_RETAIL"
LOCK_STOCK = "LOCK_STOCK"

#: Trade types that move stock to another warehouse.
TRANSFER_TRADES = {TRADE_TRANSFER, TRADE_TRANSFER_EXTERNAL_WH}


def order_action(order: dict) -> Optional[str]:
    """The restock operation an online order carries out, or None."""
    if order.get("transferToWarehouseId") or order.get("transferToWarehouseName"):
        return REPLENISH_RETAIL  # e.g. Booking → "Vernon 2640(E-commerce)"
    trade = order.get("tradeType")
    if trade in TRANSFER_TRADES:
        return REPLENISH_RETAIL
    if trade == TRADE_LOCK_STOCK:
        return LOCK_STOCK
    return None

#: Order warehouse name → the warehouse code decisions use.
WAREHOUSE_CODE = {"Ethel": "NJ(Ethel)", "Heller": "NJ(Heller)", "Vernon 2640": "CA"}

FILE = "pending.json"


# --- pull -------------------------------------------------------------------------


def _wait_audit_status(model: dict) -> int:
    """The status value the page's own list calls Wait Auditing (10 if not found)."""
    for item in model.get("statuses") or []:
        text = str(item.get("name") or item.get("text") or "").lower().replace(" ", "")
        if "waitaudit" in text or "待审核" in text:
            try:
                return int(item.get("key") if item.get("key") is not None else item.get("value"))
            except (TypeError, ValueError):
                pass
    return STATUS_WAIT_AUDIT


def _paged(client, filter_: dict) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        body = {
            "pageInfo": json.dumps({"page": page, "pageSize": 200, "sort": "createTime", "order": "desc"}),
            "filter": json.dumps(filter_),
        }
        payload = client._unwrap(client._post(ORDER_PAGED, body)) or {}
        batch = payload.get("rows") or []
        rows.extend(batch)
        if not batch or len(rows) >= (payload.get("total") or 0):
            return rows
        page += 1


def fetch(client, raw_dir: Path, log: Callable[[str], None] = lambda m: None, corp_id: str = CORP_MT) -> dict:
    """Wait Auditing online orders, with their lines; saved.

    Queried the way the online-manage page does (its model's default filter),
    as the logged-in company and as MY TRADING / MY SALES explicitly — the
    union, and how many each query found (`queries`), so an empty result can
    be told apart from a wrong query.
    """
    from pfa_tools.integrations.pfa.ids import CORP_MS

    log(tr("拉取待审核的线上订单（online-manage，Wait Auditing）…", "Pulling Wait Auditing online orders (online-manage)…"))
    model = client._unwrap(client._get(ORDER_MANAGE_FOR_ONLINE)) or {}
    base = dict(model.get("filter") or {})
    status = _wait_audit_status(model)
    variants = [("登录公司", {}), ("MY TRADING", {"corpId": corp_id}), ("MY SALES", {"corpId": CORP_MS})]
    seen: dict[str, dict] = {}
    queries = []
    for label, override in variants:
        filter_ = {**base, **override, "statuses": [status]}
        try:
            rows = _paged(client, filter_)
        except Exception as exc:  # recorded, the other queries still run
            if getattr(exc, "is_auth_error", False):
                raise
            queries.append({"label": label, "corpId": filter_.get("corpId"), "error": str(exc)})
            continue
        queries.append({"label": label, "corpId": filter_.get("corpId"), "count": len(rows)})
        for row in rows:
            seen.setdefault(row["id"], row)
    rows = list(seen.values())
    for i, row in enumerate(rows, start=1):
        details = client._unwrap(client._request("GET", ORDER_DETAILS, params={"id": row["id"]})) or {}
        row["subs"] = ((details.get("order") or {}).get("subs")) or []
        if i % 10 == 0:
            log(tr(f"待审核订单明细 {i}/{len(rows)}", f"Wait Auditing order details {i}/{len(rows)}"))
    raw = {
        "pulled_at": datetime.now().astimezone().isoformat(),
        "corp_id": corp_id,
        "status": status,
        "default_filter": base,
        "statuses": model.get("statuses"),
        "trade_types": model.get("tradeTypes"),
        "queries": queries,
        "orders": rows,
    }
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / FILE).write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    log(tr(f"待审核线上订单 {len(rows)} 张", f"{len(rows)} Wait Auditing online orders"))
    return raw


def load(raw_dir: Path) -> Optional[dict]:
    path = raw_dir / FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# --- apply --------------------------------------------------------------------------


@dataclass
class PendingLine:
    order: str
    trade: str
    warehouse: str
    product_id: str  # wholesale product id
    item: str
    quantity: float
    action: Optional[str] = None
    #: For a lock: which pool its suggestion should give up first.
    pool_first: Optional[str] = None
    deducted: float = 0.0
    matched: list[str] = field(default_factory=list)  # SKUs of the suggestions it came off
    why: str = ""  # when nothing was deducted


@dataclass
class Applied:
    decisions: list[Decision]
    lines: list[PendingLine]
    dropped: int = 0  # suggestions taken off entirely
    reduced: int = 0  # suggestions made smaller
    pulled_at: Optional[str] = None
    orders: int = 0


def lines_of(raw: dict) -> list[PendingLine]:
    out = []
    for o in raw.get("orders") or []:
        warehouse = WAREHOUSE_CODE.get(str(o.get("warehouseName") or "").strip(), str(o.get("warehouseName") or ""))
        trade = o.get("tradeType")
        action = order_action(o)
        for s in o.get("subs") or []:
            qty = s.get("quantityTotal")
            if qty is None:
                qty = s.get("quantity")
            out.append(PendingLine(
                order=str(o.get("number") or ""),
                trade=str(o.get("tradeTypeName") or trade),
                warehouse=warehouse,
                product_id=str(s.get("productId") or ""),
                item=str(s.get("number") or ""),
                quantity=float(qty or 0),
                action=action,
                pool_first=("expected" if s.get("isExpectedLock") else "on-hand") if action == LOCK_STOCK else None,
            ))
    return out


def apply(
    decisions: list[Decision],
    raw: Optional[dict],
    wholesale_of: dict[str, str],
) -> Applied:
    """Take pending order lines off the system's suggestions.

    `wholesale_of`: decision product_id → wholesale product id.
    """
    if not raw:
        return Applied(decisions=list(decisions), lines=[])
    lines = lines_of(raw)
    remaining = {id(d): float(d.quantity or 0) for d in decisions}
    took: dict[int, list[str]] = {}

    for line in lines:
        if line.action is None:
            line.why = tr(f"订单类型「{line.trade}」不对应补货操作", f"Order type \"{line.trade}\" matches no restock operation")
            continue
        candidates = [
            d for d in decisions
            if d.action == line.action
            and (d.from_warehouse or "") == line.warehouse
            and wholesale_of.get(d.product_id) == line.product_id
            and remaining[id(d)] > 0
        ]
        if line.pool_first:
            candidates.sort(key=lambda d: 0 if _pool(d) == line.pool_first else 1)
        left = line.quantity
        for d in candidates:
            if left <= 0:
                break
            take = min(left, remaining[id(d)])
            remaining[id(d)] -= take
            left -= take
            line.deducted += take
            line.matched.append(d.sku)
            took.setdefault(id(d), []).append(f"#{line.order} {take:,.0f} " + tr("件", "pcs"))
        if not line.deducted:
            line.why = tr("今天没有对应的建议（可能已审核、或今天不再需要）",
                          "No matching suggestion today (maybe already audited, or no longer needed today)")

    out: list[Decision] = []
    applied = Applied(decisions=out, lines=lines)
    for d in decisions:
        if id(d) not in took:
            out.append(d)
            continue
        left = remaining[id(d)]
        # The suggestion's own case size (bundles are sized in singles).
        case = (d.quantity / d.quantity_cases) if d.quantity and d.quantity_cases else 0
        if left <= 0:
            applied.dropped += 1
            continue
        if case > 0:
            cases = math.ceil(left / case - 1e-9)
            qty, cases_out = cases * case, cases
        else:
            qty, cases_out = left, d.quantity_cases
        orders = tr("、", ", ").join(took[id(d)])
        note = tr(f"已扣除待审核订单 {orders}（原 {d.quantity:,.0f} 件）",
                  f"Wait Auditing orders deducted: {orders} (was {d.quantity:,.0f} pcs)")
        out.append(d.model_copy(update={
            "quantity": qty, "quantity_cases": cases_out,
            "note": tr("；", "; ").join(x for x in (d.note, note) if x),
        }))
        applied.reduced += 1
    applied.pulled_at = raw.get("pulled_at")
    applied.orders = len(raw.get("orders") or [])
    return applied


def _pool(d: Decision) -> str:
    return "on-hand" if d.source_pool == "on-hand" else "expected"
