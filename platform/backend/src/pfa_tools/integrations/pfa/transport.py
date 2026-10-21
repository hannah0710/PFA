"""Overseas transport orders (运输单): which containers are on their way, and
what each one carries. Shared by every tool that needs the container side.

Overseas transport orders are listed under the shipper, Pfa Technology LLC —
the logged-in company lists none of type Overseas. One row per container
(TransportOrderPaged); its lines (TransportOrderSubSelect, POST {id}) give
each SKU's pieces, how many pieces customer orders have locked
(quantityLock), and the customer order it was bought for (orderNumber).
"""

from typing import Iterable, Optional

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.client import PfaClient
from pfa_tools.integrations.pfa.ids import CORP_PFA

#: Not received yet: in loading, in transit, being received.
NOT_RECEIVED = [ep.TRANSPORT_LOADING, ep.TRANSPORT_IN_TRANSIT, ep.TRANSPORT_RECEIVING]

_NO_ID = "00000000-0000-0000-0000-000000000000"


def overseas_filter(client: PfaClient, statuses: Iterable[int] = NOT_RECEIVED) -> dict:
    base = client.default_filter(ep.TRANSPORT_ORDER_MANAGE)
    return {**base, "corpId": CORP_PFA, "type": ep.TRANSPORT_TYPE_OVERSEAS, "statuses": list(statuses)}


def list_overseas(client: PfaClient, statuses: Iterable[int] = NOT_RECEIVED) -> list[dict]:
    """Every overseas transport order in these statuses (a few pages)."""
    return client.paged(ep.TRANSPORT_ORDER_PAGED, overseas_filter(client, statuses), sort="systemNumber", order="desc")


def lines(client: PfaClient, transport_id: str) -> list[dict]:
    """One transport order's lines, as the manage grid expands them."""
    return client.post(ep.TRANSPORT_ORDER_SUB_SELECT, id=transport_id) or []


def num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def product_id(row: dict) -> str:
    pid = row.get("productId") or ""
    return "" if pid == _NO_ID else pid


def warehouse_of(row: dict) -> tuple[Optional[str], str]:
    """(warehouse id, name) a transport order is headed for."""
    return row.get("toWarehouseId"), str(row.get("toWarehouseName") or "")
