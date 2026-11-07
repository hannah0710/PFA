"""Pull a warehouse's confirmed orders from biz.pfa.com, order first.

Starting from stock reports misses products: a product can belong to one
company (MS) while its stock sits in another's warehouse (MT) — 84113's
DBB3FU did. So the pull starts from the orders:

1. OrderLockPaged, no product, the warehouse, status Confirmed: every order
   holding stock there → the order list (and every confirmed number, to
   notice orders that disappear between pulls).
2. OrderDetails for each order within the ship-date horizon: header + lines,
   each line's unlocked stock at this warehouse (stocks[].quantityFree).
3. OrderLockPaged per product: how much each order has locked of it, on
   hand and on in-transit stock (OrderDetails doesn't say).
4. OrderExpectedSubPaged per line locked on in-transit stock and still short:
   which shipments / containers, ETA, how many.
5. StockExpectedPaged per such product, in transit and overdue: what each
   container carries and how much is still unlocked (for re-lock hints and
   the container contents view).

Confirmed orders past the horizon whose step-1 rows show everything locked on
hand also get OrderDetails (step 2b), so the pages can list them as "outside
the window, already fully locked".

About 1,000 requests for 270 orders, 6 at a time.
"""

from datetime import date, datetime, timedelta
from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa import transport
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.integrations.pfa.ids import WAREHOUSES
from pfa_tools.tools.fulfillment.models import (
    ContainerLock, Incoming, Line, Order, Snapshot, TransitContainer, TransitLine, day, split_order_no,
)

Progress = Callable[[str, int, int], None]


#: The warnings a pull saves, (Chinese, English) with `{}` for what's filled
#: in. Saved in Chinese; the result shows them in the page's language
#: (core.i18n.saved), old runs included.
W_CONTAINER_LOCKS = ("锁定的在途柜（OrderExpectedSub）没取到：{}", "Locked in-transit containers (OrderExpectedSub) weren't read: {}")
W_STOCK_EXPECTED = ("在途库存（StockExpected）没取到：{}", "In-transit stock (StockExpected) wasn't read: {}")
W_TRANSIT = ("发往本仓的在途柜（运输单）没取到：{}", "Containers bound for this warehouse (transport orders) weren't read: {}")
WARNINGS = [W_CONTAINER_LOCKS, W_STOCK_EXPECTED, W_TRANSIT]

def _noop(stage: str, done: int = 0, total: int = 0) -> None:
    pass


def order_lock_filter(client: PfaClient, corp_id: str, warehouse_id: str) -> dict:
    """OrderLockPaged's filter for every confirmed order at the warehouse.

    The default filter comes from StockSelectView, which only answers for a
    real product (the portal opens it from a product row) — so any product
    from the master is used to get it, and productId is then cleared: with no
    product, OrderLockPaged lists the warehouse's locks for all products.
    """
    products = client.paged(
        ep.PRODUCT_PAGED, client.default_filter(ep.PRODUCT_MANAGE),
        sort="updateTime", order="desc", page_size=1, max_pages=1,
    )
    if not products or not products[0].get("id"):
        raise RuntimeError(tr("商品主数据为空，拿不到订单查询的默认条件", "The product master is empty; no default order query filter"))
    base = client.default_filter(ep.STOCK_SELECT_VIEW, productId=products[0]["id"], corpId=corp_id)
    return {**base, "corpId": corp_id, "warehouseId": warehouse_id, "statuses": [ep.ORDER_CONFIRMED], "productId": ""}


def fetch(
    client: PfaClient,
    warehouse: str,
    horizon_days: int = 30,
    as_of: Optional[date] = None,
    progress: Progress = _noop,
    wait_audit_overdue_days: Optional[int] = 14,
    transit_eta_days: int = 7,
) -> dict:
    """The raw API responses for one warehouse (see build() for the shape).

    `wait_audit_overdue_days`: also read Wait Auditing orders whose ship date
    is no more than this many days past (None: none at all).
    `transit_eta_days`: open the lines of containers whose ETA is no later
    than today + this many days — those that can count as arrived."""
    warehouse_id, corp_id = WAREHOUSES[warehouse]
    as_of = as_of or date.today()
    pulled_at = datetime.now().astimezone()

    # 1. every confirmed order holding stock at the warehouse
    progress(tr("订单清单", "Order list"), 0, 0)
    base = order_lock_filter(client, corp_id, warehouse_id)
    lock_rows = client.paged(ep.ORDER_LOCK_PAGED, base, sort="createTime", order="desc")
    horizon = as_of + timedelta(days=horizon_days)
    order_ids: dict[str, str] = {}
    for row in lock_rows:
        ship = day(row.get("expectedDate"))
        if row.get("id") and (ship is None or ship <= horizon):
            order_ids.setdefault(row["id"], str(row.get("number") or ""))

    # 1b. Wait Auditing orders at the warehouse — they lock nothing yet, but
    # the same list shows them. Only those not long overdue.
    wait_rows: list[dict] = []
    if wait_audit_overdue_days is not None:
        progress(tr("待审核订单", "Wait Auditing orders"), 0, 0)
        wait_rows = client.paged(
            ep.ORDER_LOCK_PAGED, {**base, "statuses": [ep.ORDER_WAIT_AUDITING]}, sort="createTime", order="desc"
        )
        since = as_of - timedelta(days=wait_audit_overdue_days)
        for row in wait_rows:
            ship = day(row.get("expectedDate"))
            if row.get("id") and ship is not None and since <= ship <= horizon:
                order_ids.setdefault(row["id"], str(row.get("number") or ""))

    # 2. each order's header and lines
    ids = list(order_ids)
    details = client.map(
        lambda oid: client.get(ep.ORDER_DETAILS, id=oid) or {},
        ids,
        lambda d, t: progress(tr("订单明细", "Order details"), d, t),
    )
    details_by_id = dict(zip(ids, details))

    # 2b. confirmed orders past the horizon that look fully locked on hand.
    # Step-1 rows only cover lines holding a lock, so this is a shortlist;
    # build() checks it against the order's own lines.
    later_ids = [oid for oid in later_locked_candidates(lock_rows, horizon) if oid not in details_by_id]
    later = client.map(
        lambda oid: client.get(ep.ORDER_DETAILS, id=oid) or {},
        later_ids,
        lambda d, t: progress(tr("窗口外已锁足订单", "Fully locked orders beyond the window"), d, t),
    )
    later_by_id = dict(zip(later_ids, later))

    # 3. per product: each order's locks
    products = sorted({
        s.get("productId") for d in details for s in ((d.get("order") or {}).get("subs") or [])
        if s.get("productId")
    })
    product_locks = client.map(
        lambda pid: client.paged(ep.ORDER_LOCK_PAGED, {**base, "productId": pid}, sort="createTime", order="desc"),
        products,
        lambda d, t: progress(tr("逐 SKU 锁货", "Locks per SKU"), d, t),
    )
    locks_by_product = dict(zip(products, product_locks))

    # 4. shipments the short lines are locked on
    raw = {
        "version": 1, "pulled_at": pulled_at.isoformat(), "as_of": as_of.isoformat(),
        "warehouse": warehouse, "warehouse_id": warehouse_id, "corp_id": corp_id,
        "horizon_days": horizon_days, "lock_rows": lock_rows, "wait_audit_rows": wait_rows,
        "details": details_by_id,
        "later_details": later_by_id,
        "product_locks": locks_by_product,
    }
    snapshot = build(raw)
    wanted = [
        (o.id, l.product_id) for o in snapshot.orders for l in o.lines
        if l.short > 0 and l.lock_expected > 0
    ]
    # Steps 4–5 only add the container side. If one fails, the pull is still
    # worth saving (A / B / C stand on steps 1–3); the failure is shown.
    raw["warnings"] = []
    raw["expected_subs"] = {}
    try:
        sub_filter: dict = {}
        if wanted:
            sub_filter = client.default_filter(
                ep.ORDER_EXPECTED_SUB_SELECT_VIEW, orderId=wanted[0][0], productId=wanted[0][1]
            )
            if not sub_filter.get("corpId"):
                sub_filter["corpId"] = corp_id
        subs = client.map(
            lambda pair: client.paged(
                ep.ORDER_EXPECTED_SUB_PAGED, {**sub_filter, "orderId": pair[0], "productId": pair[1]},
                sort="systemNumber",
            ),
            wanted,
            lambda d, t: progress(tr("锁定的在途柜", "Locked in-transit containers"), d, t),
        )
        raw["expected_subs"] = {f"{oid}|{pid}": rows for (oid, pid), rows in zip(wanted, subs)}
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        raw["warnings"].append(W_CONTAINER_LOCKS[0].format(exc))

    # 5. what those products have in transit
    raw["incoming"] = {}
    try:
        short_products = sorted({pid for _, pid in wanted})
        incoming_filter: dict = {}
        if short_products:
            incoming_filter = client.default_filter(ep.STOCK_EXPECTED_SELECT_VIEW, productId=short_products[0])
            incoming_filter["corpId"] = incoming_filter.get("corpId") or corp_id
            if "warehouseId" in incoming_filter:
                incoming_filter["warehouseId"] = warehouse_id
        pairs = [(pid, t) for pid in short_products for t in (ep.EXPECTED_IN_TRANSIT, ep.EXPECTED_OVERDUE)]
        incoming = client.map(
            lambda pair: client.paged(
                ep.STOCK_EXPECTED_PAGED, {**incoming_filter, "productId": pair[0], "expectedType": pair[1]},
                sort="deliveryDate",
            ),
            pairs,
            lambda d, t: progress(tr("在途库存", "In-transit stock"), d, t),
        )
        for (pid, kind), rows in zip(pairs, incoming):
            raw["incoming"].setdefault(pid, {})[str(kind)] = rows
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        raw["warnings"].append(W_STOCK_EXPECTED[0].format(exc))

    # 6. every overseas container headed here and not received yet — also
    # those no order is locked on (an order may still need what's in them).
    raw["transit"] = []
    raw["transit_subs"] = {}
    try:
        progress(tr("发往本仓的在途柜", "Containers bound for this warehouse"), 0, 0)
        rows = [
            r for r in transport.list_overseas(client)
            if transport.warehouse_of(r)[0] == warehouse_id or transport.warehouse_of(r)[1] == warehouse
        ]
        raw["transit"] = rows
        until = as_of + timedelta(days=transit_eta_days)
        near = [r["id"] for r in rows if r.get("id") and (day(r.get("deliveryDate")) or date.max) <= until]
        subs = client.map(lambda tid: transport.lines(client, tid), near, lambda d, t: progress(tr("在途柜明细", "Container contents"), d, t))
        raw["transit_subs"] = dict(zip(near, subs))
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        raw["warnings"].append(W_TRANSIT[0].format(exc))
    raw["requests"] = client.requests
    return raw


def _lock_totals(lock_rows: list[dict]) -> dict[str, list[float]]:
    """Order id → [listed pieces, locked, locked on in-transit] over its step-1 rows."""
    out: dict[str, list[float]] = {}
    for row in lock_rows or []:
        if not row.get("id"):
            continue
        acc = out.setdefault(row["id"], [0.0, 0.0, 0.0])
        acc[0] += float(row.get("quantityTotal") or 0)
        acc[1] += float(row.get("quantityLock") or 0)
        acc[2] += float(row.get("quantityExpectedLock") or 0)
    return out


def later_locked_candidates(lock_rows: list[dict], horizon: date) -> list[str]:
    """Ids of confirmed orders shipping after `horizon` whose locked lines are
    all locked on hand."""
    ship = {row["id"]: day(row.get("expectedDate")) for row in lock_rows or [] if row.get("id")}
    return [
        oid for oid, (listed, locked, expected) in _lock_totals(lock_rows).items()
        if ship.get(oid) and ship[oid] > horizon and listed > 0 and not expected and locked >= listed
    ]


def _parse_order(oid: str, o: dict, warehouse_id: str, lock_of) -> Order:
    merged: dict[str, Line] = {}
    for s in o.get("subs") or []:
        pid = s.get("productId") or ""
        item = str(s.get("number") or pid)
        qty = float(s.get("quantityTotal") if s.get("quantityTotal") is not None else s.get("quantity") or 0)
        if item in merged:
            merged[item].quantity += qty
            continue
        stock = next((x for x in s.get("stocks") or [] if x.get("warehouseId") == warehouse_id), {})
        lock_total, lock_expected = lock_of(item, pid, qty)
        merged[item] = Line(
            item=item, product_id=pid, name=s.get("name") or s.get("englishName") or s.get("description") or "",
            quantity=qty, case_pack=float(s.get("rate") or 0),
            lock_total=lock_total, lock_expected=lock_expected,
            free=float(stock.get("quantityFree") or 0),
        )
    so, agent = split_order_no(str(o.get("number") or ""), o.get("externalNumber"))
    return Order(
        id=o.get("id") or oid, number=so, agent_no=agent,
        ship_date=day(o.get("expectedDate")), cancel_date=day(o.get("cancelDate")),
        customer_id=o.get("customerId") or "", customer=o.get("customerName") or "",
        rep=(o.get("repName") or "").strip(), corp=o.get("corpName") or "",
        external_corp=o.get("externalCorpName") or "", po_number=o.get("poNumber") or "",
        amount=float(o.get("amount") or 0), pallets=float(o.get("pallets") or 0),
        arrival_status=o.get("arrivalStatusName") or "", note=o.get("bak") or "",
        status=o.get("statusName") or "",
        lines=list(merged.values()),
    )


def _later_locked(raw: dict, warehouse_id: str) -> list[Order]:
    """Step 2b's orders, kept only when their step-1 on-hand locks cover every
    piece on the order (a lock never exceeds its line, so every line is full)."""
    totals = _lock_totals(raw.get("lock_rows") or [])
    out = []
    for oid, resp in (raw.get("later_details") or {}).items():
        o = (resp or {}).get("order") or {}
        if not o:
            continue
        _, locked, expected = totals.get(oid, [0.0, 0.0, 0.0])
        order = _parse_order(oid, o, warehouse_id, lambda item, pid, qty: (0.0, 0.0))
        if order.lines and not expected and locked >= order.quantity:
            for line in order.lines:
                line.lock_total = line.quantity
            out.append(order)
    return sorted(out, key=lambda o: (o.ship_date or date.max, o.number))


def build(raw: dict) -> Snapshot:
    """Raw responses → Snapshot. Works on a partial raw too (steps 1–3)."""
    warehouse_id = raw.get("warehouse_id") or ""
    locks: dict[tuple[str, str], list[float]] = {}
    for pid, rows in (raw.get("product_locks") or {}).items():
        for row in rows or []:
            key = (str(row.get("number") or ""), pid)
            acc = locks.setdefault(key, [0.0, 0.0])
            acc[0] += float(row.get("quantityLock") or 0)
            acc[1] += float(row.get("quantityExpectedLock") or 0)

    orders: list[Order] = []
    for oid, resp in (raw.get("details") or {}).items():
        o = (resp or {}).get("order") or {}
        if not o:
            continue
        number = str(o.get("number") or "")
        orders.append(_parse_order(
            oid, o, warehouse_id, lambda item, pid, qty, number=number: tuple(locks.get((number, pid), [0.0, 0.0])),
        ))

    number_of = {o.id: o.number for o in orders}
    item_of = {(o.id, l.product_id): l.item for o in orders for l in o.lines}
    container_locks = []
    for key, rows in (raw.get("expected_subs") or {}).items():
        oid, pid = key.split("|", 1)
        for r in rows or []:
            container_locks.append(ContainerLock(
                order_number=number_of.get(oid, ""), item=item_of.get((oid, pid), ""), product_id=pid,
                quantity=float(r.get("transportLockedQuantity") or 0), eta=day(r.get("stockExpectedDate")),
                container=r.get("transportContainerNo") or "", loading_order=r.get("transportOrderNo") or "",
                shipment=r.get("transportOrderNumber") or "",
                status=r.get("transportStatusName") or str(r.get("transportStatus") or ""),
                transport_type=r.get("transportTypeName") or str(r.get("transportType") or ""),
            ))

    incoming = []
    for pid, by_kind in (raw.get("incoming") or {}).items():
        for kind, rows in (by_kind or {}).items():
            for r in rows or []:
                incoming.append(Incoming(
                    product_id=pid, item=str(r.get("number") or ""), eta=day(r.get("deliveryDate")),
                    quantity=float(r.get("quantityExpected") or 0),
                    quantity_locked=float(r.get("quantityExpectedLock") or 0),
                    container=r.get("containerNumber") or "", loading_order=r.get("orderNumber") or "",
                    shipment=r.get("transportOrderNumber") or "", overdue=str(kind) == str(ep.EXPECTED_OVERDUE),
                ))

    transit = []
    subs = raw.get("transit_subs") or {}
    for r in raw.get("transit") or []:
        lines: dict[str, TransitLine] = {}
        for x in subs.get(r.get("id")) or []:
            pid = transport.product_id(x)
            key = pid or str(x.get("number") or "")
            line = lines.setdefault(key, TransitLine(
                product_id=pid, item=str(x.get("number") or ""),
                name=x.get("englishName") or x.get("name") or "",
            ))
            line.pieces += transport.num(x.get("quantityTotal"))
            line.locked += transport.num(x.get("quantityLock"))
            order = str(x.get("orderNumber") or "")
            if order and order not in line.customer_order.split(", "):
                line.customer_order = ", ".join(v for v in (line.customer_order, order) if v)
        transit.append(TransitContainer(
            id=r.get("id") or "", shipment=r.get("systemNumber") or "",
            container=(r.get("containerNumber") or "").strip(), loading_order=r.get("orderNumber") or "",
            eta=day(r.get("deliveryDate")), status=r.get("statusName") or "", lines=list(lines.values()),
        ))

    pulled = datetime.fromisoformat(raw["pulled_at"]) if raw.get("pulled_at") else datetime.now().astimezone()
    return Snapshot(
        pulled_at=pulled, warehouse=raw.get("warehouse") or "", warehouse_id=warehouse_id, source="live",
        as_of=date.fromisoformat(raw["as_of"]) if raw.get("as_of") else pulled.date(),
        horizon_days=int(raw.get("horizon_days") or 30), orders=orders,
        confirmed_numbers=sorted({str(r.get("number") or "") for r in raw.get("lock_rows") or []} - {""}),
        wait_audit_numbers=sorted({str(r.get("number") or "") for r in raw.get("wait_audit_rows") or []} - {""}),
        container_locks=container_locks, incoming=incoming, transit=transit,
        later_locked=_later_locked(raw, warehouse_id), requests=int(raw.get("requests") or 0),
        warnings=list(raw.get("warnings") or []),
    )


def probe(client: PfaClient, warehouse: str) -> dict:
    """One sample response from each endpoint, to check field names."""
    warehouse_id, corp_id = WAREHOUSES[warehouse]
    out: dict = {}
    base = order_lock_filter(client, corp_id, warehouse_id)
    out["OrderLockPaged.filter"] = base
    rows = client.paged(ep.ORDER_LOCK_PAGED, base, sort="createTime", order="desc", max_pages=1, page_size=5)
    out["OrderLockPaged(all)"] = rows[:2]
    if not rows:
        return out
    detail = client.get(ep.ORDER_DETAILS, id=rows[0]["id"]) or {}
    order = detail.get("order") or {}
    out["OrderDetails.order"] = {k: v for k, v in order.items() if k != "subs"}
    subs = order.get("subs") or []
    out["OrderDetails.sub"] = subs[0] if subs else None
    if subs:
        pid = subs[0]["productId"]
        out["OrderLockPaged(product)"] = client.paged(
            ep.ORDER_LOCK_PAGED, {**base, "productId": pid}, sort="createTime", order="desc", max_pages=1, page_size=3
        )
        sub_filter = client.default_filter(ep.ORDER_EXPECTED_SUB_SELECT_VIEW, orderId=order.get("id"), productId=pid)
        out["OrderExpectedSubSelectView.filter"] = sub_filter
        out["OrderExpectedSubPaged"] = client.paged(
            ep.ORDER_EXPECTED_SUB_PAGED, {**sub_filter, "corpId": sub_filter.get("corpId") or corp_id,
                                          "orderId": order.get("id"), "productId": pid},
            sort="systemNumber", max_pages=1, page_size=5,
        )
        inc_filter = client.default_filter(ep.STOCK_EXPECTED_SELECT_VIEW, productId=pid)
        out["StockExpectedSelectView.filter"] = inc_filter
        for kind in (ep.EXPECTED_IN_TRANSIT, ep.EXPECTED_OVERDUE):
            out[f"StockExpectedPaged({kind})"] = client.paged(
                ep.STOCK_EXPECTED_PAGED, {**inc_filter, "corpId": inc_filter.get("corpId") or corp_id,
                                          "productId": pid, "expectedType": kind},
                sort="deliveryDate", max_pages=1, page_size=5,
            )
    out["requests"] = client.requests
    return out
