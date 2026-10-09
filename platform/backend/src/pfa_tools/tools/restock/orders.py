"""Unconfirmed wholesale orders — the demand release rule 2a waits for.

Read from the order list behind biz.pfa.com/stock/sale-stock-manage
(`/Orders/OrderLockPaged`), one (company, warehouse) at a time as the page
does, filtered to status 10 "Wait Auditing" — orders not yet confirmed, so
nothing is locked for them. Each order's `quantityTotal` is how much of this
SKU it wants.

An order only counts as wholesale demand when it's live and priced like one:

* not DC Temu (customer code 026691) — that's e-commerce drop-ship;
* expected ship date no more than 14 days past (as of the pull) — on
  2026-10-07, 60 of 83 unconfirmed orders were over 60 days late and holding
  40,190 pcs; they aren't going to be confirmed;
* this SKU's line, after line and order-level discount, at least 90% of the
  product's unit price (product/manage) — a deep-discount order isn't worth
  pulling e-commerce stock back for. Prices come from `/Orders/OrderDetails`,
  fetched only for orders that pass the first two checks. A line whose price
  can't be read is kept (and counted as such), rather than silently dropped.

Raw shape, saved to raw/orders.json for --replay:

    {"as_of": "YYYY-MM-DD",
     "dc_temu_customer_id": "<id or null>",
     "orders": {"<product_id>|<warehouse name>": [<order rows>]},
     "details": {"<order id>": <OrderDetails response>},
     "products": {"<product_id>": {"wholesale_product_id": ..., "unit_price": ...}}}
"""

from collections import Counter
from datetime import date, timedelta
from typing import Optional

from pfa_tools.tools.restock.config import (
    ORDER_MAX_OVERDUE_DAYS,
    ORDER_MIN_PRICE_SHARE,
    ORDER_WAREHOUSE_REGION,
)

DC_TEMU_NAME_HINT = "temu"

#: `order.discountModel` values (the portal's enums.orderDiscountMode).
DISCOUNT_RATE = 0

SKIP_DC_TEMU = "dc temu"
SKIP_OVERDUE = "overdue"
SKIP_LOW_PRICE = "low price"
COUNTED = "counted"
COUNTED_PRICE_UNKNOWN = "counted, price unknown"


def is_dc_temu(order: dict, dc_temu_customer_id: Optional[str]) -> bool:
    if dc_temu_customer_id:
        return order.get("customerId") == dc_temu_customer_id
    # The id lookup failed: fall back to the name, which is what a person
    # would scan the list for.
    return DC_TEMU_NAME_HINT in str(order.get("customerName") or "").lower()


def is_overdue(order: dict, as_of: date, max_days: int = ORDER_MAX_OVERDUE_DAYS) -> bool:
    raw = str(order.get("expectedDate") or "")[:10]
    if not raw:
        return False
    try:
        expected = date.fromisoformat(raw)
    except ValueError:
        return False
    return expected < as_of - timedelta(days=max_days)


def line_price(details: Optional[dict], wholesale_product_id: str) -> Optional[float]:
    """This product's per-piece price on the order, after the line's discount
    and a percentage order-level discount. None when it can't be read."""
    order = (details or {}).get("order") or {}
    line = next(
        (s for s in order.get("subs") or [] if s.get("productId") == wholesale_product_id),
        None,
    )
    if line is None:
        return None
    price = line.get("discountedPrice")
    if price is None:
        price = line.get("price")
    if price is None:
        return None
    price = float(price)
    discount = float(order.get("discount") or 0)
    if order.get("discountModel") == DISCOUNT_RATE and discount > 0:
        price *= 1 - discount / 100
    return price


def classify(
    order: dict, product_id: str, raw: dict, as_of: date,
    max_overdue_days: int = ORDER_MAX_OVERDUE_DAYS,
) -> str:
    if is_dc_temu(order, raw.get("dc_temu_customer_id")):
        return SKIP_DC_TEMU
    if is_overdue(order, as_of, max_overdue_days):
        return SKIP_OVERDUE
    product = (raw.get("products") or {}).get(product_id) or {}
    unit = float(product.get("unit_price") or 0)
    price = line_price(
        (raw.get("details") or {}).get(order.get("id")),
        product.get("wholesale_product_id") or "",
    )
    if price is None or unit <= 0:
        return COUNTED_PRICE_UNKNOWN
    if price < ORDER_MIN_PRICE_SHARE * unit:
        return SKIP_LOW_PRICE
    return COUNTED


def needs_details(
    order: dict, raw: dict, as_of: date, max_overdue_days: int = ORDER_MAX_OVERDUE_DAYS
) -> bool:
    """Whether the price check is still to be made — so details are fetched
    only for orders that survive the cheap checks."""
    return not is_dc_temu(order, raw.get("dc_temu_customer_id")) and not is_overdue(
        order, as_of, max_overdue_days
    )


def _as_of(raw: dict, today: Optional[date]) -> date:
    if today is not None:
        return today
    stamped = raw.get("as_of")
    return date.fromisoformat(stamped) if stamped else date.today()


def assess(
    raw: dict, today: Optional[date] = None, max_overdue_days: int = ORDER_MAX_OVERDUE_DAYS
) -> tuple[dict[str, float], Counter]:
    """({f"{product_id}|{region}": counted pcs}, Counter of order verdicts)."""
    as_of = _as_of(raw, today)
    totals: dict[str, float] = {}
    verdicts: Counter = Counter()
    for key, rows in (raw.get("orders") or {}).items():
        product_id, warehouse = key.split("|", 1)
        region = ORDER_WAREHOUSE_REGION.get(warehouse)
        if region is None:
            continue
        for order in rows:
            verdict = classify(order, product_id, raw, as_of, max_overdue_days)
            verdicts[verdict] += 1
            if verdict in (COUNTED, COUNTED_PRICE_UNKNOWN):
                k = f"{product_id}|{region}"
                totals[k] = totals.get(k, 0.0) + float(order.get("quantityTotal") or 0)
    return totals, verdicts


def uncommitted_by_region(raw: dict, today: Optional[date] = None) -> dict[str, float]:
    """{f"{product_id}|{region}": unconfirmed wholesale pcs worth waiting for}."""
    return assess(raw, today)[0]
