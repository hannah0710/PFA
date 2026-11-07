"""Pull every overseas container still on its way from biz.pfa.com.

1. TransportOrderPaged under Pfa Technology LLC (the shipper — the default
   corp lists no overseas orders), type Overseas, status In Loading / In
   Transit / Receiving: one row per container — number, loading order, ETA,
   destination warehouse, status. About 3 pages.
2. TransportOrderSubSelect per container in scope: its SKUs, and how many
   pieces of each customer orders have locked (quantityLock).
3. Only with `check_orders`, for the locked SKUs of containers still at sea:
   a. OrderLockPaged per (warehouse, product): confirmed orders holding it on
      in-transit stock, with their ship dates;
   b. OrderExpectedSubPaged per (order, product) whose ship date is earlier
      than the container's arrival + `order_window_days` — which container
      the lock is on (the API only answers for one order + one product);
   c. OrderDetails for the orders that turn out to wait on a container,
      for the cancel date.

4. Target-warehouse changes: the log (OperationInfoSelect) of every container
   in scope, and of those seen in scope within `move_days` that aren't on the
   list any more (sent elsewhere and received since, say — looked up again by
   number; history.py remembers them).
   For each change within `move_days`: the orders locked on that container,
   at the warehouse it was headed for before and the one it's headed for now.

OrderExpectedSubPaged / StockExpectedPaged can't be listed in bulk (blank
order or product → nothing), hence the narrowing in 3.
"""

from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.integrations.pfa.ids import CORP_PFA
from pfa_tools.integrations.pfa.parse import day
from pfa_tools.tools.transit.history import History, seen_before
from pfa_tools.tools.transit.models import Change, Container, Line, OrderHit, OrderLock, Snapshot
from pfa_tools.tools.transit.scope import in_scope
from pfa_tools.tools.transit.settings import Settings
from pfa_tools.tools.transit.unload import arrival_day, is_stale

Progress = Callable[[str, int, int], None]

LIVE_STATUSES = [ep.TRANSPORT_LOADING, ep.TRANSPORT_IN_TRANSIT, ep.TRANSPORT_RECEIVING]
#: Orders that hold stock: confirmed, being prepared, and abnormal — the portal
#: marks an order abnormal when the in-transit stock it was locked on changes
#: (a container sent elsewhere), so those matter most here.
ORDER_STATUSES = [ep.ORDER_CONFIRMED, ep.ORDER_PREPARING, ep.ORDER_ABNORMAL]
ALL_STATUSES = [ep.TRANSPORT_CANCELED, ep.TRANSPORT_WAIT, *LIVE_STATUSES, ep.TRANSPORT_ARRIVED]
#: How the log words a target-warehouse change, in either language.
WAREHOUSE_CHANGE = ("target warehouse change", "目标仓库变更")
_NO_ID = "00000000-0000-0000-0000-000000000000"

#: The warnings a pull saves, (Chinese, English) with `{}` for what's filled
#: in. Saved in Chinese; the result shows them in the page's language
#: (core.i18n.saved), old runs included.
W_ORDERS = ("锁柜订单没查完：{}", "Not all locked orders were checked: {}")
W_MOVES = ("改仓记录没查完：{}", "Not all warehouse-change logs were read: {}")
WARNINGS = [W_ORDERS, W_MOVES]


def _noop(stage: str, done: int = 0, total: int = 0) -> None:
    pass


def transport_filter(client: PfaClient) -> dict:
    base = client.default_filter(ep.TRANSPORT_ORDER_MANAGE)
    return {**base, "corpId": CORP_PFA, "type": ep.TRANSPORT_TYPE_OVERSEAS, "statuses": LIVE_STATUSES}


def order_lock_filter(client: PfaClient, corp_id: str, warehouse_id: str) -> dict:
    """OrderLockPaged's filter for confirmed orders at a warehouse.

    Its default comes from StockSelectView, which only answers for a real
    product, so any product from the master is used to get it (same as the
    fulfillment tool's pull).
    """
    products = client.paged(
        ep.PRODUCT_PAGED, client.default_filter(ep.PRODUCT_MANAGE),
        sort="updateTime", order="desc", page_size=1, max_pages=1,
    )
    if not products or not products[0].get("id"):
        raise RuntimeError(tr("商品主数据为空，拿不到订单查询的默认条件", "The product master is empty; no default order query filter"))
    base = client.default_filter(ep.STOCK_SELECT_VIEW, productId=products[0]["id"], corpId=corp_id)
    return {**base, "corpId": corp_id, "warehouseId": warehouse_id, "statuses": ORDER_STATUSES, "productId": ""}


def fetch(
    client: PfaClient,
    settings: Settings,
    as_of: Optional[date] = None,
    progress: Progress = _noop,
    past: Optional[History] = None,
) -> dict:
    """The raw API responses (see build() for the shape)."""
    as_of = as_of or date.today()
    raw: dict[str, Any] = {
        "version": 1, "pulled_at": datetime.now().astimezone().isoformat(), "as_of": as_of.isoformat(),
        "warnings": [], "subs": {}, "lock_filters": {}, "product_locks": {}, "expected_subs": {}, "details": {},
        "logs": {}, "others": [],
    }

    # 1. every overseas container still on its way
    progress(tr("运输单清单", "Transport orders"), 0, 0)
    raw["transport_orders"] = client.paged(ep.TRANSPORT_ORDER_PAGED, transport_filter(client), sort="systemNumber", order="desc")
    containers = in_scope([container_from(r) for r in raw["transport_orders"]], settings.warehouse_list())

    # 2. what each one carries
    ids = [c.id for c in containers]
    subs = client.map(
        lambda cid: client.post(ep.TRANSPORT_ORDER_SUB_SELECT, id=cid) or [],
        ids,
        lambda d, t: progress(tr("柜内明细", "Container contents"), d, t),
    )
    raw["subs"] = dict(zip(ids, subs))

    if settings.check_orders:
        try:
            _fetch_orders(client, raw, containers, settings, as_of, progress)
        except PfaApiError as exc:
            if exc.is_auth_error:
                raise
            raw["warnings"].append(W_ORDERS[0].format(exc))
    try:
        _fetch_moves(client, raw, containers, settings, past, progress)
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        raw["warnings"].append(W_MOVES[0].format(exc))
    raw["requests"] = client.requests
    return raw


def is_warehouse_change(description: str) -> bool:
    text = description.lower()
    return any(w in text for w in WAREHOUSE_CHANGE)


def _fetch_moves(client: PfaClient, raw: dict, containers: list[Container], settings: Settings,
                 past: Optional[History], progress: Progress) -> None:
    since = datetime.now().astimezone() - timedelta(days=settings.move_days)
    # a. the log of every container in scope, and of the ones seen in scope
    #    lately that have left the on-the-way list since
    live_ids = {r.get("id") for r in raw["transport_orders"]}
    wanted = {w.lower() for w in settings.warehouse_list()}
    gone = {
        cid: t for cid, t in (past or {}).items()
        if cid not in live_ids and t.points and t.points[-1].at >= since
        and (not wanted or t.points[-1].warehouse.lower() in wanted)
    }
    ids = [c.id for c in containers] + list(gone)
    logs = client.map(
        lambda cid: client.post(ep.OPERATION_INFO_SELECT, id=cid, sourceType=ep.OPERATION_SOURCE_TRANSPORT) or [],
        ids,
        lambda d, t: progress(tr("修改记录", "Change logs"), d, t),
    )
    raw["logs"] = {
        cid: [e for e in rows if is_warehouse_change(str(e.get("description") or ""))]
        for cid, rows in zip(ids, logs)
    }
    # the latest change in the window: the one a move is shown for
    last_change = {
        cid: max(at for e in rows if (at := _at(e)) and at >= since)
        for cid, rows in raw["logs"].items()
        if any((at := _at(e)) and at >= since for e in rows)
    }
    if not last_change:
        return

    # b. moved containers no longer on the list: where they are now
    base = client.default_filter(ep.TRANSPORT_ORDER_MANAGE)
    lost = [cid for cid in gone if cid in last_change and gone[cid].shipment]
    found = client.map(
        lambda cid: client.paged(
            ep.TRANSPORT_ORDER_PAGED,
            {**base, "corpId": CORP_PFA, "keyword": gone[cid].shipment, "statuses": ALL_STATUSES},
            sort="systemNumber", max_pages=1,
        ),
        lost,
        lambda d, t: progress(tr("已离开在途的改仓柜", "Moved containers no longer in transit"), d, t),
    )
    raw["others"] = [r for cid, rows in zip(lost, found) for r in rows or [] if r.get("id") == cid]
    extra = [r["id"] for r in raw["others"]]
    subs = client.map(lambda cid: client.post(ep.TRANSPORT_ORDER_SUB_SELECT, id=cid) or [], extra)
    raw["subs"].update(dict(zip(extra, subs)))

    # c. orders locked on a moved container, at the warehouse it was headed
    #    for before its first change in the window and the one it's headed for now
    if not settings.check_orders:
        return
    now = {c.id: c for c in [*containers, *(container_from(r) for r in raw["others"])]}
    keys: dict[tuple[str, str], str] = {}
    names: dict[str, str] = {}
    for cid, at in last_change.items():
        c = now.get(cid)
        if c is None:
            continue
        old = seen_before(past or {}, cid, at)
        products = set(_locked_products(raw["subs"].get(cid)))
        sides = [(c.warehouse_id, c.corp_id)]
        if old:
            # SKUs locked then — by the container's own lock count, and by
            # the orders seen locked on it (the two don't always agree)
            pid_of = {l.item: l.product_id for l in old.lines if l.product_id}
            products |= {l.product_id for l in old.lines if l.locked > 0 and l.product_id}
            products |= {o.product_id or pid_of.get(o.item, "") for o in old.orders} - {""}
            sides.append((old.warehouse_id, old.corp_id))
            names[old.warehouse_id] = old.warehouse
        for wid, corp in set(sides):
            if wid and corp:
                for pid in products:
                    keys[(wid, pid)] = corp
    raw["warehouse_names"] = names
    _lock_orders(client, raw, keys, lambda o, w, p: True, set(last_change), progress)


def _fetch_orders(client: PfaClient, raw: dict, containers: list[Container], settings: Settings,
                  as_of: date, progress: Progress) -> None:
    """Orders waiting on containers still at sea, where the ship date is at risk."""
    # Locked SKUs by (warehouse, product); each with the latest day one of its
    # containers can arrive.
    latest: dict[tuple[str, str], date] = {}
    corp_of: dict[str, str] = {}
    for c in containers:
        if not (c.on_water and c.warehouse_id and c.corp_id) or is_stale(c, settings, as_of):
            continue
        corp_of[c.warehouse_id] = c.corp_id
        arrive = max(arrival_day(c, settings) or as_of + timedelta(days=settings.horizon_days), as_of)
        for pid in _locked_products(raw["subs"].get(c.id)):
            key = (c.warehouse_id, pid)
            latest[key] = max(latest.get(key, arrive), arrive)
    window = timedelta(days=settings.order_window_days)

    def at_risk(order: dict, wid: str, pid: str) -> bool:
        ship = day(order.get("expectedDate"))
        return ship is None or ship < latest[(wid, pid)] + window

    _lock_orders(client, raw, {k: corp_of[k[0]] for k in latest}, at_risk, {c.id for c in containers}, progress)


def _locked_products(sub_rows: Optional[list]) -> list[str]:
    return [
        r["productId"] for r in sub_rows or []
        if r.get("productId") and r["productId"] != _NO_ID and (r.get("quantityLock") or 0) > 0
    ]


def _lock_orders(
    client: PfaClient,
    raw: dict,
    keys: dict[tuple[str, str], str],
    wanted: Callable[[dict, str, str], bool],
    ours: set[str],
    progress: Progress,
) -> None:
    """Which orders hold these (warehouse, product) on one of `ours`.

    a. OrderLockPaged per (warehouse, product): confirmed orders holding it
       on in-transit stock;
    b. OrderExpectedSubPaged per (order, product) that `wanted` keeps —
       which container the lock is on (the API only answers for one order +
       one product);
    c. OrderDetails for the orders that wait on one of `ours`, for the
       cancel date.

    Adds to raw's caches and skips what an earlier call already fetched.
    """
    if not keys:
        return
    for wid, corp in sorted({(w, c) for (w, _), c in keys.items()}):
        if wid not in raw["lock_filters"]:
            progress(tr("订单查询条件", "Order query filter"), 0, 0)
            raw["lock_filters"][wid] = order_lock_filter(client, corp, wid)
    todo = sorted(k for k in keys if f"{k[0]}|{k[1]}" not in raw["product_locks"])
    rows = client.map(
        lambda k: client.paged(ep.ORDER_LOCK_PAGED, {**raw["lock_filters"][k[0]], "productId": k[1]},
                               sort="createTime", order="desc"),
        todo,
        lambda d, t: progress(tr("锁货订单", "Orders holding stock"), d, t),
    )
    raw["product_locks"].update({f"{wid}|{pid}": r for (wid, pid), r in zip(todo, rows)})

    pairs: dict[tuple[str, str], str] = {}  # (order id, product id) → warehouse id
    for wid, pid in keys:
        for o in raw["product_locks"].get(f"{wid}|{pid}") or []:
            if o.get("id") and (o.get("quantityExpectedLock") or 0) > 0 and wanted(o, wid, pid):
                pairs.setdefault((o["id"], pid), wid)
    pair_list = [p for p in pairs if f"{p[0]}|{p[1]}" not in raw["expected_subs"]]
    if pair_list:
        if "expected_sub_filter" not in raw:
            raw["expected_sub_filter"] = client.default_filter(
                ep.ORDER_EXPECTED_SUB_SELECT_VIEW, orderId=pair_list[0][0], productId=pair_list[0][1]
            )
        sub_filter = raw["expected_sub_filter"]
        expected = client.map(
            lambda p: client.paged(
                ep.ORDER_EXPECTED_SUB_PAGED,
                {**sub_filter, "corpId": sub_filter.get("corpId") or keys[(pairs[p], p[1])], "orderId": p[0], "productId": p[1]},
                sort="systemNumber",
            ),
            pair_list,
            lambda d, t: progress(tr("订单锁在哪个柜", "Which container each order is locked on"), d, t),
        )
        raw["expected_subs"].update({f"{oid}|{pid}": r for (oid, pid), r in zip(pair_list, expected)})

    waiting = sorted({
        oid for (oid, pid) in pairs
        if oid not in raw["details"]
        and any(x.get("transportOrderId") in ours for x in raw["expected_subs"].get(f"{oid}|{pid}") or [])
    })
    details = client.map(
        lambda oid: (client.get(ep.ORDER_DETAILS, id=oid) or {}).get("order") or {},
        waiting,
        lambda d, t: progress(tr("订单明细", "Order details"), d, t),
    )
    raw["details"].update({oid: {k: v for k, v in d.items() if k != "subs"} for oid, d in zip(waiting, details)})


# --- raw → Snapshot ---------------------------------------------------------------


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def container_from(row: dict) -> Container:
    package = row.get("packageValue") or {}
    return Container(
        id=row.get("id") or "",
        shipment=row.get("systemNumber") or "",
        container=(row.get("containerNumber") or "").strip(),
        loading_order=row.get("orderNumber") or "",
        note=row.get("bak") or "",
        type=int(row.get("type") or ep.TRANSPORT_TYPE_OVERSEAS),
        status=int(row.get("status") or 0),
        status_name=row.get("statusName") or "",
        warehouse=row.get("toWarehouseName") or "",
        warehouse_id=row.get("toWarehouseId") or "",
        corp=row.get("toCorpName") or "",
        corp_id=row.get("toCorpId") or "",
        destination=row.get("destinationName") or "",
        origin=row.get("originName") or "",
        departure=day(row.get("departureDate")),
        eta=day(row.get("deliveryDate")),
        arrived=day(row.get("arrivedDate")),
        cases=_num(package.get("caseQuantity")),
        pieces=_num(row.get("quantity")),
        volume=_num(row.get("totalVolume")),
        receive_abnormal=bool(row.get("receiveAbnormal")),
    )


def line_from(row: dict) -> Line:
    pid = row.get("productId") or ""
    # quantity + quantityVirtual are in the line's unit; only CS is cases.
    units = _num(row.get("quantity")) + _num(row.get("quantityVirtual"))
    return Line(
        product_id="" if pid == _NO_ID else pid,
        item=row.get("number") or "",
        name=row.get("englishName") or row.get("name") or row.get("zhBak") or "",
        cases=units if (row.get("unitName") or "CS") == "CS" else 0,
        pieces=_num(row.get("quantityTotal")),
        pieces_received=_num(row.get("quantityReceived")),
        case_pack=_num(row.get("rate")),
        locked=_num(row.get("quantityLock")),
        customer_order=row.get("orderNumber") or "",
    )


def _merge(lines: list[Line]) -> list[Line]:
    """One line per SKU: the portal splits a SKU over several purchase lines."""
    out: dict[str, Line] = {}
    for l in lines:
        key = l.product_id or f"{l.item}|{l.name}"
        if key not in out:
            out[key] = l
            continue
        m = out[key]
        m.cases += l.cases
        m.pieces += l.pieces
        m.pieces_received += l.pieces_received
        m.locked += l.locked
        if l.customer_order and l.customer_order not in m.customer_order.split(", "):
            m.customer_order = ", ".join(x for x in (m.customer_order, l.customer_order) if x)
    return list(out.values())


def _at(entry: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(entry.get("operationTime") or "")).astimezone()
    except ValueError:
        return None


def build(raw: dict) -> Snapshot:
    """Raw responses → Snapshot. Works on a partial raw too (step 1 only)."""
    containers = {c.id: c for c in (container_from(r) for r in raw.get("transport_orders") or [])}
    others = {c.id: c for c in (container_from(r) for r in raw.get("others") or []) if c.id not in containers}
    every = {**containers, **others}
    for cid, rows in (raw.get("subs") or {}).items():
        c = every.get(cid)
        if c is None:
            continue
        c.lines = _merge([line_from(r) for r in rows or []])
        c.pieces_received = sum(l.pieces_received for l in c.lines)
        c.pieces = c.pieces or sum(l.pieces for l in c.lines)

    for cid, rows in (raw.get("logs") or {}).items():
        c = every.get(cid)
        if c is not None:
            c.changes = sorted(
                (Change(at=at, operator=e.get("operatorName") or "", description=e.get("description") or "")
                 for e in rows or [] if (at := _at(e))),
                key=lambda x: x.at,
            )

    # order info: ship date + customer from the per-product lock rows,
    # cancel date from the details; the order's warehouse from which
    # warehouse's lock rows it came in
    names = {**(raw.get("warehouse_names") or {}),
             **{c.warehouse_id: c.warehouse for c in every.values() if c.warehouse_id}}
    item_of = {
        r.get("productId"): r.get("number") or ""
        for rows in (raw.get("subs") or {}).values() for r in rows or [] if r.get("productId")
    }
    orders: dict[str, dict] = {}
    order_wh: dict[str, str] = {}
    order_locks: list[OrderLock] = []
    for key, rows in (raw.get("product_locks") or {}).items():
        wid, pid = key.split("|", 1)
        for o in rows or []:
            if o.get("id"):
                orders.setdefault(o["id"], o)
                order_wh.setdefault(o["id"], names.get(wid, ""))
                order_locks.append(OrderLock(
                    order_number=str(o.get("number") or ""), item=item_of.get(pid, ""), warehouse=names.get(wid, ""),
                    status=o.get("statusName") or "", ordered=_num(o.get("quantityTotal")),
                    locked=_num(o.get("quantityLock")), locked_transit=_num(o.get("quantityExpectedLock")),
                ))
    details = raw.get("details") or {}
    for key, rows in (raw.get("expected_subs") or {}).items():
        oid, pid = key.split("|", 1)
        head = orders.get(oid) or {}
        detail = details.get(oid) or {}
        for r in rows or []:
            c = every.get(r.get("transportOrderId") or "")
            if c is None:
                continue
            c.orders.append(OrderHit(
                order_number=str(r.get("orderNumber") or head.get("number") or ""),
                customer=detail.get("customerName") or head.get("customerName") or "",
                warehouse=order_wh.get(oid, ""),
                status=head.get("statusName") or "",
                corp=head.get("corpName") or detail.get("corpName") or "",
                external_corp=head.get("externalCorpName") or detail.get("externalCorpName") or "",
                item=r.get("productNumber") or "",
                product_id=pid,
                quantity=_num(r.get("transportLockedQuantity")),
                ship_date=day(detail.get("expectedDate") or head.get("expectedDate") or r.get("orderExpectedDate")),
                cancel_date=day(detail.get("cancelDate")),
            ))

    pulled = raw.get("pulled_at")
    return Snapshot(
        pulled_at=datetime.fromisoformat(pulled) if pulled else datetime.now().astimezone(),
        as_of=date.fromisoformat(raw["as_of"]) if raw.get("as_of") else date.today(),
        source="live",
        containers=list(containers.values()),
        others=list(others.values()),
        order_locks=order_locks,
        requests=int(raw.get("requests") or 0),
        warnings=list(raw.get("warnings") or []),
    )


# --- field check ----------------------------------------------------------------


def _try(fn) -> Any:
    try:
        return fn()
    except PfaApiError as exc:
        if exc.is_auth_error:
            raise
        return {"error": str(exc)}


def probe(client: PfaClient) -> dict:
    """One sample response from each transport endpoint, to check field names."""
    out: dict = {}
    flt = _try(lambda: transport_filter(client))
    out["TransportOrderPaged.filter"] = flt
    rows = _try(lambda: client.paged(ep.TRANSPORT_ORDER_PAGED, flt, sort="systemNumber",
                                     order="desc", page_size=3, max_pages=1))
    out["TransportOrderPaged"] = rows
    if isinstance(rows, list) and rows:
        out["TransportOrderSubSelect"] = _try(
            lambda: (client.post(ep.TRANSPORT_ORDER_SUB_SELECT, id=rows[0]["id"]) or [])[:3]
        )
    out["requests"] = client.requests
    return out
