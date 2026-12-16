"""Pulling from my168.com: e-commerce stock (https://www.my168.com/online-stock)
and the Temu orders uploaded there (https://www.my168.com/online-order).

- Stock: every retail SKU the account lists, per warehouse (the account sees
  NJ(Heller) and CA), a few pages of 200.
- Orders: every order created in the last `order_days` days (headers), then
  each order's lines (OnlineOrderGet) — unless an earlier pull already read
  them and the order was finished (shipped or cancelled) by then.

Times come from the server in China time (+08:00); they are stored in this
machine's local time.
"""

from datetime import date, datetime, timedelta
from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.my168 import client as api
from pfa_tools.integrations.my168.auth import sessions
from pfa_tools.integrations.my168.client import My168Client, My168Error
from pfa_tools.tools.temu_management import store

Progress = Callable[..., None]

#: Order statuses seen on my168: 0 Wait for confirmation, 20 Being shipped
#: out, 30 Shipped. Anything ≥ 30, negative, or named "cancel…" is finished.
SHIPPED = 30


def _noop(*_a, **_k) -> None:
    pass


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def local_time(value) -> Optional[str]:
    """'2026-12-15T00:20:01.583+08:00' → '2026-12-14T11:20:01-05:00' (here)."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).astimezone().isoformat(timespec="seconds")
    except ValueError:
        return None


def is_final(status, status_name: str) -> bool:
    try:
        code = int(status)
    except (TypeError, ValueError):
        code = 0
    return code >= SHIPPED or code < 0 or "cancel" in (status_name or "").lower()


def stock_rows(row: dict) -> list[dict]:
    out = []
    for s in row.get("sum") or []:
        out.append({
            "retail_sku": str(row.get("number") or "").strip(),
            "warehouse": str(s.get("warehouseName") or "?"),
            "name": str(row.get("name") or ""),
            "retail_available": _num(s.get("quantityAvailable")),
            "wait_receive": _num(s.get("quantityWaitReceive")),
            "outbounding": _num(s.get("quantityOutbounding")),
            "abnormal": _num(s.get("quantityAbnormal")),
            "wholesale_available": _num(s.get("quantityWholesaleAvaialble")),  # (sic)
            "wholesale_locked": _num(s.get("quantityOrderLock")),
            "case_rate": int(_num(s.get("rate"))) or None,
            "image_path": str(row.get("imagePath") or ""),
        })
    return out


def order_header(o: dict) -> dict:
    return {
        "id": o["id"], "number": str(o.get("number") or ""), "shop": str(o.get("shopName") or ""),
        "platform": str(o.get("platformName") or ""), "warehouse": str(o.get("warehouseName") or ""),
        "status": o.get("status"), "status_name": str(o.get("statusName") or ""),
        "created_at": local_time(o.get("createTime")), "confirmed_at": local_time(o.get("confirmTime")),
        "delivered_at": local_time(o.get("deliveryTime")),
    }


def order_detail(o: dict) -> dict:
    lines = []
    for sub in o.get("subs") or []:
        items = [{"id": it["id"], "product_number": str(it.get("productNumber") or ""),
                  "product_name": str(it.get("productName") or ""), "quantity": _num(it.get("quantity"))}
                 for it in sub.get("items") or []]
        if not items:
            # A plain line ships its own product.
            items = [{"id": sub["id"] + ":self", "product_number": str(sub.get("productNumber") or ""),
                      "product_name": str(sub.get("productName") or ""), "quantity": _num(sub.get("quantity"))}]
        lines.append({
            "id": sub["id"], "shop_sku": str(sub.get("shopProductNumber") or "").strip(),
            "shop_name": str(sub.get("shopProductName") or ""), "product_number": str(sub.get("productNumber") or ""),
            "quantity": _num(sub.get("quantity")), "items": items,
        })
    return {"lines": lines, "final": is_final(o.get("status"), str(o.get("statusName") or ""))}


# Up to this many SKUs are read one by one (a few at a time); more, and the
# whole stock list is read instead.
STOCK_BY_NUMBER_MAX = 40


def read_stock(client: My168Client, warehouse_ids: Optional[list[str]] = None,
               numbers: Optional[list[str]] = None,
               progress: Optional[Callable[[int, int], None]] = None) -> list[dict]:
    """Retail SKUs' stock, one row per SKU and warehouse (stock_rows): every
    SKU, or with `numbers` just those. my168's search by number matches
    parts of numbers too, so the rows are kept only for an exact match."""
    if warehouse_ids is None:
        warehouse_ids = [w["key"] for w in client.warehouses()]

    def query(number: str) -> list[dict]:
        return client.paged(api.STOCK_PAGED, {"customerCode": None, "number": number, "name": "",
                                              "warehouseIds": warehouse_ids, "queryTypes": []})

    if numbers is not None and len(numbers) <= STOCK_BY_NUMBER_MAX:
        wanted = sorted({n.strip().upper() for n in numbers if n.strip()})
        found = client.map(query, wanted, progress)
        rows = [row for n, got in zip(wanted, found) for row in got
                if str(row.get("number") or "").strip().upper() == n]
    else:
        rows = query("")
    return [r for row in rows for r in stock_rows(row)]


def fetch(order_days: int, concurrency: int = 6, progress: Optional[Progress] = None) -> dict:
    """Log in if needed; pull stock and orders; save both. Returns a summary."""
    progress = progress or _noop
    progress(tr("登录 my168（请在弹出的 Chrome 窗口里登录）", "Logging in to my168 (sign in in the Chrome window that opens)"))
    session = sessions.get()
    try:
        with My168Client(session, concurrency=concurrency) as client:
            warehouse_ids = [w["key"] for w in client.warehouses()]
            progress(tr("读取 my168 库存", "Reading my168 stock"))
            stock = read_stock(client, warehouse_ids)

            progress(tr("读取 my168 订单", "Reading my168 orders"))
            since = (date.today() - timedelta(days=order_days)).isoformat() + " 00:00:00"
            heads = client.paged(api.ORDER_PAGED, {
                "onlineShopIds": [], "warehouseIds": warehouse_ids, "number": "", "createTimeBegin": since,
                "createTimeEnd": None, "productNumber": "", "wholesaleProductNumber": "", "productName": "",
                "status": None, "statuses": [], "outboundStatuses": [], "orderOperationExceptions": [],
                "orderSourceExceptions": [], "waybillRequestStatuses": [], "inquiryStatuses": [],
            })
            headers = [order_header(o) for o in heads]
            todo = sorted(store.orders_needing_detail([h["id"] for h in headers]))
            label = tr("读取订单明细", "Reading order lines")
            progress(label, 0, len(todo))
            got = client.map(lambda i: client.post(api.ORDER_GET, id=i), todo,
                             progress=lambda d, t: progress(label, d, t))
            details = {i: order_detail(o or {}) for i, o in zip(todo, got)}
            requests = client.requests
    except My168Error as exc:
        if exc.is_auth_error:
            sessions.forget()
            raise RuntimeError(tr("my168 登录已失效，请重新拉取（会再弹出登录窗口）。",
                                  "The my168 login expired; pull again (the login window opens again).")) from exc
        raise

    store.save_orders(headers, details)
    warnings = []
    if not stock:
        warnings.append(tr("my168 没有返回任何库存。", "my168 returned no stock."))
    pull_id = store.save_pull(stock, requests, len(headers), warnings)
    return {"pull": pull_id, "stock_rows": len(stock), "orders": len(headers), "details_read": len(todo),
            "requests": requests}
