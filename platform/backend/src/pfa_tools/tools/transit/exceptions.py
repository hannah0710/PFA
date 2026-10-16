"""What needs a look: late containers, stuck or doubtful records, orders at risk.

Three groups, the way the exceptions page shows them:

* late — in transit and the ETA passed more than `overdue_grace_days` ago;
* stuck / doubtful — receiving for longer than `receiving_stuck_days`; late
  beyond `stale_days` (mostly arrived but never received in the system); the
  portal's own 收货异常 flag; no destination warehouse;
* orders — a customer order line waits on a container that reaches the
  warehouse after (or within `order_window_days` of) its ship date;
* moved — the container was sent to another warehouse (see moves.py).
"""

from datetime import date, timedelta
from typing import Optional

from pydantic import BaseModel

from pfa_tools.tools.transit.models import Container, Move
from pfa_tools.tools.transit.settings import Settings
from pfa_tools.tools.transit.unload import arrival_day, is_stale

LATE = "late"
STUCK = "stuck"
ORDERS = "orders"
MOVED = "moved"
GROUPS = {LATE: "ETA 已过仍未到", STUCK: "卸货卡住 / 状态可疑", ORDERS: "影响客户订单", MOVED: "目标仓调整"}

HIGH, MEDIUM, LOW = "high", "medium", "low"
_RANK = {HIGH: 0, MEDIUM: 1, LOW: 2}


class Issue(BaseModel):
    group: str
    kind: str
    severity: str
    key: str  # container key
    container_id: str
    warehouse: str = ""
    title: str
    detail: str = ""
    days: int = 0  # how late / how long, for sorting
    order_number: str = ""


def _issue(c: Container, group: str, kind: str, severity: str, title: str, detail: str = "", days: int = 0, **kw) -> Issue:
    return Issue(group=group, kind=kind, severity=severity, key=c.key, container_id=c.id,
                 warehouse=c.warehouse, title=title, detail=detail, days=days, **kw)


def _md(d: Optional[date]) -> str:
    return f"{d.month}/{d.day}" if d else "—"


def for_container(c: Container, settings: Settings, as_of: date) -> list[Issue]:
    out: list[Issue] = []
    late = (as_of - c.eta).days if c.eta else 0

    if c.on_water and c.eta and is_stale(c, settings, as_of):
        out.append(_issue(
            c, STUCK, "stale", LOW, f"ETA {c.eta.isoformat()} 已过 {late} 天仍是 {c.status_name or 'In Transit'}",
            "多半已经到了但系统没收货，或运输单该取消；需要在门户里核对。", late,
        ))
    elif c.on_water and c.eta and late > settings.overdue_grace_days:
        out.append(_issue(
            c, LATE, "overdue", LOW if c.parcel else HIGH if late > 7 else MEDIUM,
            f"ETA {_md(c.eta)} 已过 {late} 天，还没开始收货",
            f"{c.status_name or 'In Transit'} · {c.destination or ''} · {c.note or ''}".strip(" ·"), late,
        ))

    if c.receiving:
        start = c.arrived or arrival_day(c, settings)
        days = (as_of - start).days if start else 0
        if days > settings.receiving_stuck_days:
            got = f"已收 {c.pieces_received:,.0f} / {c.pieces:,.0f} 件" if c.pieces else ""
            out.append(_issue(
                c, STUCK, "receiving_stuck", LOW if days > settings.stale_days else MEDIUM,
                f"收货中已 {days} 天（{_md(start)} 开始）", got, days,
            ))

    if c.receive_abnormal:
        out.append(_issue(c, STUCK, "flagged", MEDIUM, "门户标记了收货异常", c.status_name))
    if not c.warehouse and not c.parcel:
        out.append(_issue(c, STUCK, "no_warehouse", LOW, "没有目的仓", f"目的港 {c.destination or '—'}"))

    if c.on_water and not is_stale(c, settings, as_of):
        arrive = max(arrival_day(c, settings) or as_of, as_of)
        by_order: dict[str, list] = {}
        for o in c.orders:
            if not settings.excluded(o.customer):
                by_order.setdefault(o.order_number, []).append(o)
        for number, hits in by_order.items():
            o = hits[0]
            if o.cancel_date and arrive > o.cancel_date:
                sev, why = HIGH, f"到柜 {_md(arrive)} 晚于 Cancel {_md(o.cancel_date)}"
            elif o.ship_date and arrive > o.ship_date:
                sev, why = HIGH, f"到柜 {_md(arrive)} 晚于 Ship {_md(o.ship_date)}"
            elif o.ship_date and arrive > o.ship_date - timedelta(days=settings.order_window_days):
                sev, why = MEDIUM, f"到柜 {_md(arrive)}，离 Ship {_md(o.ship_date)} 不到 {settings.order_window_days} 天"
            else:
                continue
            items = "、".join(f"{h.item} {h.quantity:,.0f} 件" for h in hits)
            out.append(_issue(
                c, ORDERS, "order_late", sev, f"订单 {number} {o.customer}".strip(), f"{why} · {items}",
                (arrive - o.ship_date).days if o.ship_date else 0, order_number=number,
            ))
    return out


def for_move(m: Move, settings: Settings) -> Issue:
    old = [o for o in m.orders if o.side == "from" and not settings.excluded(o.customer)]
    pieces = sum(o.quantity for o in old)
    route = f"{m.from_warehouse or '原仓未知'} → {m.to_warehouse or m.warehouse_now or '—'}"
    detail = (f"原仓 {len({o.order_number for o in old})} 张订单 / {pieces:,.0f} 件锁在这个柜上"
              + ("，改仓后锁已不在本柜" if any(not o.still_locked for o in old) else "") if old
              else f"{m.status_name} · 改仓人 {m.operator or '—'}")
    return Issue(group=MOVED, kind="moved", severity=HIGH if old else MEDIUM, key=m.key,
                 container_id=m.container_id, warehouse=m.to_warehouse or m.warehouse_now,
                 title=f"{m.at.astimezone():%m/%d %H:%M} 改仓 {route}", detail=detail)


def find(containers: list[Container], settings: Settings, as_of: date, moves: list[Move] = ()) -> list[Issue]:
    issues = [i for c in containers for i in for_container(c, settings, as_of)]
    issues += [for_move(m, settings) for m in moves]
    issues.sort(key=lambda i: (list(GROUPS).index(i.group), _RANK[i.severity], -i.days))
    return issues
