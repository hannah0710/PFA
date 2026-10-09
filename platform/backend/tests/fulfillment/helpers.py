"""Small synthetic orders for the rule tests (no real customer data)."""

from datetime import date, datetime

from pfa_tools.tools.fulfillment.models import ContainerLock, Incoming, Line, Order, Snapshot

AS_OF = date(2026, 10, 8)


def line(item, qty, lock=0, expected=0, free=0, pid=None):
    return Line(item=item, product_id=pid or f"p-{item}", quantity=qty,
                lock_total=lock, lock_expected=expected, free=free)


def order(number, ship, lines, customer="Shop", cancel=None, agent="", rep="Ann", **kw):
    return Order(id=f"id-{number}", number=number, agent_no=agent, ship_date=ship, cancel_date=cancel,
                 customer=customer, rep=rep, lines=lines, **kw)


def lock(order_number, item, qty, container="", loading="", eta=AS_OF):
    return ContainerLock(order_number=order_number, item=item, product_id=f"p-{item}", quantity=qty,
                         container=container, loading_order=loading, eta=eta)


def incoming(item, qty, locked, container="", loading="", eta=AS_OF):
    return Incoming(product_id=f"p-{item}", item=item, quantity=qty, quantity_locked=locked,
                    container=container, loading_order=loading, eta=eta)


def snapshot(orders, locks=(), incoming_rows=(), confirmed=None):
    return Snapshot(pulled_at=datetime(2026, 10, 8, 12), warehouse="Vernon 2640", as_of=AS_OF,
                    orders=list(orders), container_locks=list(locks), incoming=list(incoming_rows),
                    confirmed_numbers=confirmed if confirmed is not None else [o.number for o in orders])
