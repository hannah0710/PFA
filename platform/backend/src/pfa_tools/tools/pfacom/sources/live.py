"""Pull PFA.com's sales orders from biz.pfa.com.

The payment records only answer under PFA.com's own company, so the pull
switches the login there first and back to where it was at the end. The
switch invalidates the token it started with (the new one replaces it in
the token store) and also changes the company the person sees in their own
Chrome until it's switched back — which `fetch` always does, even on failure.

1. OrderPaged, corpId PFA.com, every status, created since `HISTORY_FROM`:
   one row per order (a few pages). Older orders are pulled too, so a
   customer's first order is known.
2. OperationInfoSelect (sourceType 1) per order: its change log — who
   created it, audits, cancels (operator "Auto Created" = the system), and
   completion. An order that was closed (completed / cancelled) at the last
   pull and still is reuses that pull's log.
3. InvoiceReceiveCollectionPagedForSales: every payment and refund under
   PFA.com, matched to orders by number. Manual entries (check, wire) carry a
   date only, Stripe the real time.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.integrations.pfa.ids import CORP_PFACOM
from pfa_tools.integrations.pfa.parse import day
from pfa_tools.tools.pfacom.models import Event, Order, Payment, Snapshot

Progress = Callable[[str, int, int], None]

HISTORY_FROM = "2024-01-01T00:00:00"
#: Orders whose log won't change any more.
CLOSED = {ep.ORDER_COMPLETED, ep.ORDER_CANCELED, ep.ORDER_UNPAID_TIMEOUT, ep.ORDER_REJECTED}
_EMPTY_TIME = "0001-01-01"


def _noop(stage: str, done: int = 0, total: int = 0) -> None:
    pass


def _switch(client: PfaClient, corp_id: str) -> str:
    """Switch the login's company; the new token."""
    payload = client.post(ep.CHANGE_LOGIN_CORP, corpId=corp_id) or {}
    token = (payload.get("value") or {}).get("identity")
    if not token:
        raise RuntimeError("切换公司没有返回新的登录凭证")
    return token


def _corp_key(home: dict, name: str) -> Optional[str]:
    for corp in home.get("corps") or []:
        if (corp.get("name") or "").strip().lower() == (name or "").strip().lower():
            return corp.get("key")
    return None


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
    }
    with PfaClient(token, concurrency=concurrency) as client:
        home = client.get(ep.HOME_INDEX) or {}
        raw["login_corp"] = home.get("corpName") or ""
        back_to = _corp_key(home, raw["login_corp"])
        on_pfacom = (raw["login_corp"] or "").lower() == "pfa.com"
        if on_pfacom or not _corp_key(home, "PFA.com"):
            if not on_pfacom:
                raw["warnings"].append("这个账号不能切换到 PFA.com：付款记录没有读到，是否付款按订单的发票状态，没有付款时间。")
            _pull(client, raw, previous, progress, payments=on_pfacom)
            raw["requests"] = client.requests
            return raw, token
        progress("切换到 PFA.com", 0, 0)
        pfa_token = _switch(client, CORP_PFACOM)
        raw["requests"] = client.requests

    final = pfa_token
    with PfaClient(pfa_token, concurrency=concurrency) as client:
        try:
            _pull(client, raw, previous, progress, payments=True)
        finally:
            if back_to:
                progress(f"切回 {raw['login_corp']}", 0, 0)
                try:
                    final = _switch(client, back_to)
                except (PfaApiError, RuntimeError) as exc:
                    raw["warnings"].append(f"没能切回 {raw['login_corp']}（{exc}），请在门户右上角手动切回。")
            raw["requests"] += client.requests
    return raw, final


def _pull(client: PfaClient, raw: dict, previous: Optional[dict], progress: Progress, payments: bool) -> None:
    progress("订单列表", 0, 0)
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
        lambda d, t: progress("订单日志", d, t),
    )
    raw["logs"].update(zip(todo, logs))

    if not payments:
        return
    progress("付款记录", 0, 0)
    try:
        f = {**client.default_filter(ep.INVOICE_COLLECTION_QUERY), "corpId": CORP_PFACOM}
        raw["collections"] = client.paged(ep.INVOICE_COLLECTION_PAGED, f, sort="payTime", order="desc")
        raw["payments_read"] = True
    except PfaApiError as exc:
        if exc.is_auth_error and exc.error_code != 1005:
            raise
        raw["warnings"].append(f"付款记录没有读到（{exc.message}）：是否付款按订单的发票状态，没有付款时间。")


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


def build(raw: dict) -> Snapshot:
    by_number: dict[str, list[Payment]] = {}
    for row in raw.get("collections") or []:
        by_number.setdefault(str(row.get("targetNumber") or ""), []).append(_payment(row))
    logs = raw.get("logs") or {}
    orders = [
        order_from(r, logs.get(r["id"]) or [], by_number.get(str(r.get("number") or ""), []))
        for r in raw.get("orders") or []
        if r.get("createTime") or r.get("orderTime")
    ]
    return Snapshot(
        pulled_at=datetime.fromisoformat(raw["pulled_at"]),
        as_of=date.fromisoformat(raw["as_of"]),
        orders=orders,
        login_corp=raw.get("login_corp") or "",
        payments_read=bool(raw.get("payments_read")),
        requests=int(raw.get("requests") or 0),
        warnings=list(raw.get("warnings") or []),
    )

