"""Which confirmed orders this run looks at.

In: ship date (expected date) no later than today + the window — overdue
orders included. Out: the excluded customers (DC Temu, MY TRADING INC), and
inter-company orders (customer MY SALES LLC) unless switched on.
"""

from datetime import date, timedelta
from typing import Optional

from pfa_tools.integrations.pfa.ids import CUSTOMER_IDS
from pfa_tools.tools.fulfillment.models import Order, norm_name
from pfa_tools.tools.fulfillment.settings import Settings

OUT_NO_SHIP_DATE = "没有预计发货日"
OUT_BEYOND_WINDOW = "超出窗口"
OUT_EXCLUDED = "排除客户"
OUT_INTERCOMP = "Inter-comp"


def _matches(order: Order, names: list[str]) -> bool:
    customer = norm_name(order.customer)
    for name in names:
        key = norm_name(name)
        if customer == key:
            return True
        known_id = CUSTOMER_IDS.get(key)
        if known_id and order.customer_id == known_id:
            return True
    return False


def why_out(order: Order, as_of: date, settings: Settings, window_days: Optional[int] = None) -> Optional[str]:
    """None when the order is in scope, else the reason it isn't."""
    if order.ship_date is None:
        return OUT_NO_SHIP_DATE
    window = settings.window_days if window_days is None else window_days
    if order.ship_date > as_of + timedelta(days=window):
        return OUT_BEYOND_WINDOW
    if _matches(order, settings.names("excluded_customers")):
        return OUT_EXCLUDED
    if not settings.include_intercomp and _matches(order, settings.names("intercomp_customers")):
        return OUT_INTERCOMP
    return None


def in_scope(orders: list[Order], as_of: date, settings: Settings, window_days: Optional[int] = None):
    """(orders in scope, {reason: count} for the rest)."""
    kept, out = [], {}
    for order in orders:
        reason = why_out(order, as_of, settings, window_days)
        if reason is None:
            kept.append(order)
        else:
            out[reason] = out.get(reason, 0) + 1
    return kept, out


def is_big_customer(customer: str, settings: Settings) -> bool:
    name = norm_name(customer)
    return any(norm_name(b) in name for b in settings.names("big_customers") if b)
