"""Pull PFA.com's sales orders from biz.pfa.com.

The orders and the WMS are read under the login's own company. The payment
records only answer under PFA.com's, so the pull switches there last and
back afterwards. The switch invalidates the token it started with (the new
one replaces it in the token store) and also changes the company the person
sees in their own Chrome. Since 2026-11-10 a login on PFA.com has no
companies listed and every switch out is refused; a new sign-in starts back
on the person's own company. `raw["ended_on_pfacom"]` says the pull was left
there, and the token is then dropped so the next pull signs in again.

1. OrderPaged, corpId PFA.com, every status, created since `HISTORY_FROM`:
   one row per order (a few pages). Older orders are pulled too, so a
   customer's first order is known.
2. OperationInfoSelect (sourceType 1) per order: its change log — who
   created it, audits, cancels (operator "Auto Created" = the system), and
   completion. An order that was closed (completed / cancelled) at the last
   pull and still is reuses that pull's log.
3. wms.pfa.com: the outbound orders of
   the warehouses PFA.com orders ship from (MY SALES' Ethel / Heller, MY
   TRADING's Vernon), matched by the fulfilling company's order number
   ("@93482"): status and when the warehouse got it. For shipped ones, the
   details give the lines' allocate / pick / ship times — at most
   `WMS_DETAILS_PER_PULL` new ones a pull, the rest kept from earlier pulls.
4. InvoiceReceiveCollectionPagedForSales: every payment and refund under
   PFA.com, matched to orders by number. Manual entries (check, wire) carry a
   date only, Stripe the real time.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

import httpx

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.integrations.pfa.ids import (
    CORP_MS,
    CORP_MT,
    CORP_PFACOM,
    WAREHOUSE_ETHEL,
    WAREHOUSE_HELLER,
    WAREHOUSE_VERNON,
)
from pfa_tools.integrations.pfa.parse import day
from pfa_tools.tools.pfacom.models import Event, Order, Payment, Shipment, Snapshot

Progress = Callable[[str, int, int], None]

HISTORY_FROM = "2024-01-01T00:00:00"
#: Outbound orders are looked up from here (two months before checkout went
#: live); older orders keep the portal's completion time, which is the same
#: moment (the system completes the order when the WMS ships it).
WMS_FROM = "2026-06-14T00:00:00+08:00"
#: Orders whose log won't change any more.
CLOSED = {ep.ORDER_COMPLETED, ep.ORDER_CANCELED, ep.ORDER_UNPAID_TIMEOUT, ep.ORDER_REJECTED}
_EMPTY_TIME = "0001-01-01"
#: wms.pfa.com is touchy: after about 210 detail requests in a couple of
#: minutes (at six or at two at a time), every pfa.com host dropped this
#: machine's connections for about four minutes. So the pull asks for at
#: most this many details, of shipped orders only; those are kept for good,
#: and the history fills in over a few pulls.
WMS_CONCURRENCY = 2
WMS_DETAILS_PER_PULL = 40
#: The warehouses PFA.com orders ship from: name (as on the order) → (WMS
#: warehouse id, owning company).
WMS_WAREHOUSES = {
    "Ethel": (WAREHOUSE_ETHEL, CORP_MS),
    "Heller": (WAREHOUSE_HELLER, CORP_MS),
    "Vernon 2640": (WAREHOUSE_VERNON, CORP_MT),
}


#: The warnings a pull saves, (Chinese, English) with `{}` for what's filled
#: in. Saved in Chinese; the result shows them in the page's language
#: (core.i18n.saved), old runs included.
W_NO_SWITCH = (
    "这个账号不能切换到 PFA.com（或切过去之后切不回来）：付款记录没有读到，是否付款按订单的发票状态，没有付款时间。",
    "This account can't switch to PFA.com (or couldn't switch back): payments weren't read, so paid follows "
    "the order's invoice status and there are no payment times.",
)
W_NOT_BACK = (
    "没能切回 {}（{}），请在门户右上角手动切回。",
    "Couldn't switch back to {} ({}); switch back by hand at the portal's top right.",
)
W_NO_PAYMENTS = (
    "付款记录没有读到（{}）：是否付款按订单的发票状态，没有付款时间。",
    "Payments weren't read ({}): paid follows the order's invoice status and there are no payment times.",
)
W_WAREHOUSE = (
    "仓库 {} 不在出库记录的读取范围里，这些单的发货用时按门户完成时间。",
    "Warehouse {} isn't among the outbound records read; those orders' ship time uses the portal's completion time.",
)
W_WMS_DETAILS = ("仓库出库明细没有读完（{}）：下次拉取再补。", "Not all outbound order details were read ({}): the next pull fills them in.")
W_NO_WMS = (
    "仓库出库记录没有读到（{}）：发货用时按门户完成时间，没有分段。",
    "Warehouse outbound orders weren't read ({}): ship time uses the portal's completion time, without stages.",
)
W_STUCK = (
    "没能切回 {}（{}）：账号现在停在 PFA.com，请退出 biz.pfa.com 再重新登录。下次拉取也会重新登录。",
    "Couldn't switch back to {} ({}): the account is now on PFA.com. Sign out of biz.pfa.com and sign in again. The next pull signs in again too.",
)
W_WMS_KEPT = (
    "仓库 {} 的出库记录没有读到（{}）：沿用上次读到的数据，仓库进度可能不是最新。",
    "Outbound orders for {} weren't read ({}): using the last ones read, so warehouse progress may be out of date.",
)
WARNINGS = [W_NO_SWITCH, W_NOT_BACK, W_NO_PAYMENTS, W_WAREHOUSE, W_WMS_DETAILS, W_NO_WMS, W_WMS_KEPT, W_STUCK]


def _noop(stage: str, done: int = 0, total: int = 0) -> None:
    pass


def _switch(client: PfaClient, corp_id: str) -> str:
    """Switch the login's company; the new token."""
    payload = client.post(ep.CHANGE_LOGIN_CORP, corpId=corp_id) or {}
    token = (payload.get("value") or {}).get("identity")
    if not token:
        raise RuntimeError(tr("切换公司没有返回新的登录凭证", "Switching company returned no new login token"))
    return token


#: Home/Index's corps list leaves out the company the login is on, so the
#: one to switch back to is looked up here first.
_KNOWN_CORPS = {"my sales llc": CORP_MS, "my trading inc": CORP_MT, "pfa.com": CORP_PFACOM}


def _corp_key(home: dict, name: str) -> Optional[str]:
    name = (name or "").strip().lower()
    for corp in home.get("corps") or []:
        if (corp.get("name") or "").strip().lower() == name:
            return corp.get("key")
    return _KNOWN_CORPS.get(name)


def fetch(
    token: str,
    concurrency: int = 6,
    previous: Optional[dict] = None,
    progress: Progress = _noop,
) -> tuple[dict, str]:
    """(raw responses, the token to keep using). See build() for the shape."""
    raw: dict[str, Any] = {
        "version": 1, "pulled_at": datetime.now().astimezone().isoformat(), "as_of": date.today().isoformat(),
        "warnings": [], "orders": [], "logs": {}, "collections": [], "payments_read": False, "requests": 0,
        "wms": [], "wms_read": False,
    }
    with PfaClient(token, concurrency=concurrency) as client:
        home = client.get(ep.HOME_INDEX) or {}
        raw["login_corp"] = home.get("corpName") or ""
        back_to = _corp_key(home, raw["login_corp"])
        on_pfacom = (raw["login_corp"] or "").lower() == "pfa.com"
        can_switch = any((c.get("key") or "") == CORP_PFACOM for c in home.get("corps") or [])
        _pull(client, raw, previous, progress)
        raw["requests"] = client.requests
    _wms(token, concurrency, raw, previous, progress)

    if on_pfacom:
        raw["ended_on_pfacom"] = True
        with PfaClient(token, concurrency=concurrency) as client:
            _payments(client, raw, progress)
            raw["requests"] += client.requests
        return raw, token
    if not back_to or not can_switch:
        # Without a way back, switching would strand the person's own session on PFA.com.
        raw["warnings"].append(W_NO_SWITCH[0])
        return raw, token

    progress(tr("切换到 PFA.com", "Switching to PFA.com"), 0, 0)
    with PfaClient(token, concurrency=concurrency) as client:
        final = _switch(client, CORP_PFACOM)
        raw["requests"] += client.requests
    with PfaClient(final, concurrency=concurrency) as client:
        try:
            _payments(client, raw, progress)
        finally:
            progress(tr(f"切回 {raw['login_corp']}", f"Switching back to {raw['login_corp']}"), 0, 0)
            try:
                final = _switch(client, back_to)
            except (PfaApiError, RuntimeError) as exc:
                raw["warnings"].append(W_STUCK[0].format(raw["login_corp"], exc))
                raw["ended_on_pfacom"] = True
            raw["requests"] += client.requests
    return raw, final


def _pull(client: PfaClient, raw: dict, previous: Optional[dict], progress: Progress) -> None:
    progress(tr("订单列表", "Order list"), 0, 0)
    base = client.default_filter(ep.ORDER_MANAGE)
    filter_ = {**base, "corpId": CORP_PFACOM, "statuses": [], "beginDate": HISTORY_FROM, "endDate": None}
    raw["orders"] = client.paged(ep.ORDER_PAGED, filter_, sort="createTime", order="desc")

    old_status = {r["id"]: r.get("status") for r in (previous or {}).get("orders") or []}
    old_logs = (previous or {}).get("logs") or {}
    todo = []
    for r in raw["orders"]:
        if r["id"] in old_logs and r.get("status") in CLOSED and old_status.get(r["id"]) == r.get("status"):
            raw["logs"][r["id"]] = old_logs[r["id"]]
        else:
            todo.append(r["id"])
    logs = client.map(
        lambda oid: client.post(ep.OPERATION_INFO_SELECT, id=oid, sourceType=ep.OPERATION_SOURCE_SALE_ORDER) or [],
        todo,
        lambda d, t: progress(tr("订单日志", "Order logs"), d, t),
    )
    raw["logs"].update(zip(todo, logs))


def _payments(client: PfaClient, raw: dict, progress: Progress) -> None:
    progress(tr("付款记录", "Payments"), 0, 0)
    try:
        f = {**client.default_filter(ep.INVOICE_COLLECTION_QUERY), "corpId": CORP_PFACOM}
        raw["collections"] = client.paged(ep.INVOICE_COLLECTION_PAGED, f, sort="payTime", order="desc")
        raw["payments_read"] = True
    except PfaApiError as exc:
        if exc.is_auth_error and exc.error_code != 1005:
            raise
        raw["warnings"].append(W_NO_PAYMENTS[0].format(exc.message))


def _wms(token: str, concurrency: int, raw: dict, previous: Optional[dict], progress: Progress) -> None:
    """raw["wms"]: the outbound orders of PFA.com's orders, with their lines'
    times. A warehouse that can't be read keeps the last rows read for it."""
    recent = [r for r in raw["orders"] if r.get("externalNumber") and (r.get("createTime") or "") >= WMS_FROM[:10]]
    if not recent:
        return
    wanted = {r["externalNumber"] for r in recent}
    since = max(WMS_FROM, min(r.get("createTime") or "" for r in recent))
    names = {r.get("warehouseName") or "" for r in recent}
    unknown = sorted(n for n in names if n and n not in WMS_WAREHOUSES)
    if unknown:
        raw["warnings"].append(W_WAREHOUSE[0].format('、'.join(unknown)))
    old_rows = (previous or {}).get("wms") or []
    old = {r["id"]: r for r in old_rows}
    known = sorted(names & WMS_WAREHOUSES.keys())
    rows: list[dict] = []
    failed: dict[str, Any] = {}
    progress(tr("仓库出库记录", "Warehouse outbound orders"), 0, 0)
    try:
        with PfaClient(token, concurrency=min(concurrency, WMS_CONCURRENCY), service=ep.WMS_SERVICE) as client:
            base = client.default_filter(ep.WMS_SO_MANAGE)
            for name in known:
                warehouse_id, corp_id = WMS_WAREHOUSES[name]
                f = {**base, "corpId": corp_id, "warehouseId": warehouse_id, "externalNumber": "@",
                     "beginCreateTime": since, "endCreateTime": None}
                try:
                    found = client.paged(ep.WMS_SO_PAGED, f, sort="createTime", order="desc")
                except (PfaApiError, RuntimeError, httpx.HTTPError) as exc:
                    failed[name] = exc
                    continue
                if not found:
                    # It has recent orders, so an empty list means the login can't see it.
                    failed[name] = "no rows returned"
                rows += [r for r in found
                         if r.get("externalNumber") in wanted and r.get("status") != ep.WMS_SO_CANCELED]
            # Only a shipped order's lines are final; newest first, so the
            # latest weeks get their stages first.
            todo = []
            for r in rows:
                if r.get("status") != ep.WMS_SO_SHIPPED:
                    continue
                if (old.get(r["id"]) or {}).get("lines"):
                    r["lines"] = old[r["id"]]["lines"]
                else:
                    todo.append(r)
            todo = sorted(todo, key=lambda r: r.get("createTime") or "", reverse=True)[:WMS_DETAILS_PER_PULL]
            try:
                details = client.map(
                    lambda r: (client.get(ep.WMS_SO_DETAILS, id=r["id"]) or {}).get("soOrder") or {},
                    todo,
                    lambda d, t: progress(tr("仓库出库明细", "Outbound order details"), d, t),
                )
            except (PfaApiError, RuntimeError, httpx.HTTPError) as exc:
                details = []
                raw["warnings"].append(W_WMS_DETAILS[0].format(exc))
            for r, d in zip(todo, details):
                r["lines"] = [{k: s.get(k) for k in ("createTime", "pickTime", "shippedTime")}
                              for s in d.get("allocateSubs") or []]
            raw["requests"] += client.requests
    except (PfaApiError, RuntimeError, httpx.HTTPError) as exc:
        # The orders are already in hand: a WMS failure only loses the stages.
        rows, failed = [], {name: exc for name in known}
    if failed:
        kept = [r for r in old_rows if r.get("warehouseName") in failed and r.get("externalNumber") in wanted]
        reason = next(iter(failed.values()))
        rows += kept
        raw["warnings"].append(
            W_WMS_KEPT[0].format("、".join(sorted(failed)), reason) if kept else W_NO_WMS[0].format(reason)
        )
    keep = ("id", "number", "warehouseName", "externalNumber", "status", "statusName", "createTime", "lines")
    raw["wms"] = [{k: r.get(k) for k in keep} for r in rows]
    raw["wms_read"] = len(failed) < len(known) or not known


# --- raw → Snapshot ---------------------------------------------------------------


def _time(value) -> Optional[datetime]:
    text = str(value or "")
    if not text or text.startswith(_EMPTY_TIME):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


#: Stripe payments carry the US wall clock at UTC−7 labelled +08:00: read
#: that way, 11526's payment lands 23 s after checkout (as +08:00 it would
#: be 15 h before), and no Stripe payment precedes its order. Manual entries
#: (check, wire) are a date at midnight Pacific with the right offset.
STRIPE_OFFSET = timezone(timedelta(hours=-7))


def _pay_time(row: dict) -> Optional[datetime]:
    at = _time(row.get("payTime"))
    if at and (row.get("paymentTypeName") or "").lower() == "stripe":
        at = at.replace(tzinfo=STRIPE_OFFSET)
    return at


def _payment(row: dict) -> Payment:
    return Payment(
        at=_pay_time(row),
        refund=(row.get("actionName") or "").lower() == "refund",
        method=row.get("paymentTypeName") or "",
        amount=float(row.get("amount") or 0),
        status=row.get("statusName") or "",
    )


def order_from(row: dict, log: list[dict], payments: list[Payment]) -> Order:
    bill = row.get("billAddress") or {}
    package = row.get("packageValue") or {}
    return Order(
        id=row["id"],
        number=str(row.get("number") or ""),
        customer_id=row.get("customerId") or "",
        customer=(row.get("customerName") or "").strip(),
        customer_code=row.get("customerCode") or "",
        contact=bill.get("contacts") or "",
        state=bill.get("provinceCode") or bill.get("province") or "",
        city=bill.get("city") or "",
        user_name=row.get("userName") or "",
        rep=(row.get("repName") or "").strip(),
        is_pfa_order=bool(row.get("isPfaOrder")),
        is_platform=bool(row.get("isPlatform")),
        quote_number=row.get("customerQuoteNumber") or "",
        trade_type=row.get("tradeTypeName") or "",
        status=int(row.get("status") or 0),
        status_name=row.get("statusName") or "",
        term=row.get("termTypeName") or "",
        transport=row.get("transportTypeName") or "",
        warehouse=row.get("warehouseName") or "",
        external_corp=row.get("externalCorpName") or "",
        external_number=row.get("externalNumber") or "",
        amount=float(row.get("amount") or 0),
        gross_profit=float(row.get("grossProfitAmount") or 0),
        freight=float(row.get("freightCustomer") or 0),
        pieces=float(row.get("quantity") or 0) or float(package.get("pieceQuantity") or 0),
        paid_amount=float(row.get("paidAmount") or 0),
        invoice_status=row.get("invoiceStatusName") or "",
        created_at=_time(row.get("createTime")) or _time(row.get("orderTime")),
        ship_date=day(row.get("expectedDate")),
        pay_by=day(row.get("requirePayDate")),
        completed_at=_time(row.get("deliveryTime")),
        events=sorted(
            (Event(at=t, operator=e.get("operatorName") or "", description=e.get("description") or "")
             for e in log if (t := _time(e.get("operationTime")))),
            key=lambda e: e.at,
        ),
        payments=sorted(payments, key=lambda p: (p.at is None, p.at.timestamp() if p.at else 0)),
    )


def _latest(lines: list[dict], key: str) -> Optional[datetime]:
    """The last line's time, once every line has one."""
    times = [_time(line.get(key)) for line in lines]
    return max(times) if times and all(times) else None


def shipment_from(row: dict) -> Shipment:
    lines = row.get("lines") or []
    allocated = [t for line in lines if (t := _time(line.get("createTime")))]
    return Shipment(
        number=row.get("number") or "",
        warehouse=row.get("warehouseName") or "",
        status=int(row.get("status") or 0),
        status_name=row.get("statusName") or "",
        released_at=_time(row.get("createTime")),
        allocated_at=min(allocated) if allocated else None,
        picked_at=_latest(lines, "pickTime"),
        shipped_at=_latest(lines, "shippedTime"),
    )


def build(raw: dict) -> Snapshot:
    by_number: dict[str, list[Payment]] = {}
    for row in raw.get("collections") or []:
        by_number.setdefault(str(row.get("targetNumber") or ""), []).append(_payment(row))
    shipments: dict[str, list[Shipment]] = {}
    for row in raw.get("wms") or []:
        shipments.setdefault(row.get("externalNumber") or "", []).append(shipment_from(row))
    logs = raw.get("logs") or {}
    orders = [
        order_from(r, logs.get(r["id"]) or [], by_number.get(str(r.get("number") or ""), []))
        for r in raw.get("orders") or []
        if r.get("createTime") or r.get("orderTime")
    ]
    for o in orders:
        found = shipments.get(o.external_number) if o.external_number else None
        o.shipments = sorted(found or [], key=lambda s: (s.released_at is None, s.released_at.timestamp() if s.released_at else 0))
    return Snapshot(
        pulled_at=datetime.fromisoformat(raw["pulled_at"]),
        as_of=date.fromisoformat(raw["as_of"]),
        orders=orders,
        login_corp=raw.get("login_corp") or "",
        payments_read=bool(raw.get("payments_read")),
        wms_read=bool(raw.get("wms_read")),
        requests=int(raw.get("requests") or 0),
        warnings=list(raw.get("warnings") or []),
    )

