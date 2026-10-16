"""Synthetic containers for the transit tests (2026-10-15 is a Thursday)."""

from datetime import date, datetime, timedelta
from typing import Optional

from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.tools.transit.models import Container, Line, OrderHit, Snapshot

AS_OF = date(2026, 10, 15)
_n = 0


def box(
    eta: Optional[date] = AS_OF,
    warehouse: str = "Vernon 2640",
    container: Optional[str] = None,
    status: int = ep.TRANSPORT_IN_TRANSIT,
    lines: Optional[list[Line]] = None,
    orders: Optional[list[OrderHit]] = None,
    **kw,
) -> Container:
    global _n
    _n += 1
    return Container(
        id=f"t{_n}", shipment=f"CQ{_n:04d}", container=f"TEST{_n:07d}" if container is None else container,
        loading_order=f"2026MT-{_n}", status=status, warehouse=warehouse, eta=eta,
        destination="Los Angeles", lines=lines or [], orders=orders or [], **kw,
    )


def days(n: int) -> date:
    return AS_OF + timedelta(days=n)


def line(item: str, pieces: float, locked: float = 0) -> Line:
    return Line(product_id=f"p-{item}", item=item, pieces=pieces, cases=pieces / 10, case_pack=10, locked=locked)


def hit(number: str, ship: Optional[date], cancel: Optional[date] = None) -> OrderHit:
    return OrderHit(order_number=number, customer="Burlington", item="x", quantity=10, ship_date=ship, cancel_date=cancel)


def snapshot(containers: list[Container]) -> Snapshot:
    return Snapshot(pulled_at=datetime(2026, 10, 15, 9, 0).astimezone(), as_of=AS_OF, containers=containers)
