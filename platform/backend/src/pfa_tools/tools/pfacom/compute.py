"""A saved pull + a date range → everything the pages show. Pure: same
snapshot, settings and range, same result.

Each order gets:
- **channel**: `quote` (销售报价单下单 — linked to a CQ sales quotation),
  `self` (客户自助下单 — placed at pfa.com checkout by the customer), or
  `staff` (销售直接录入 — entered by staff without a quotation, including a
  pfa.com order created by a staff account). Staff accounts are the people
  who created the orders not placed at checkout.
- **outcome**: completed / canceled / open. A cancel is `timeout` (status
  Cancelled (Unpaid Timeout), or cancelled by the system), `customer` (by the
  account that placed it) or `internal` (by staff).
- **ready**: when it could ship — a Prepaid order once paid, any other once
  audited (else created). **Lead** = shipped − ready, shipped being the
  WMS's last line out (else the portal's completion, the same moment: the
  system completes the order when the WMS ships it). With the WMS times the
  lead splits into stages: ready → released to the warehouse → allocation
  starts → picked → shipped.

The range picks orders by the day they were created, in the settings' time
zone. Tests and excluded customers are left out of every number.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Optional
from zoneinfo import ZoneInfo

from pfa_tools.core.i18n import saved, tr
from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.tools.pfacom.models import Order, Snapshot
from pfa_tools.tools.pfacom.settings import Settings
from pfa_tools.tools.pfacom.sources import live

#: key → (Chinese, English); the pages get the label in their language.
CHANNELS = {
    "self": ("客户自助下单", "Self-serve"),
    "quote": ("销售报价单下单", "Sales quotation"),
    "staff": ("销售直接录入", "Entered by sales"),
}
OUTCOMES = {"completed": ("已完成", "Completed"), "canceled": ("已取消", "Canceled"), "open": ("进行中", "Open")}
CANCEL_REASONS = {
    "timeout": ("超时未付款", "Unpaid timeout"),
    "customer": ("客户自己取消", "Canceled by customer"),
    "internal": ("内部取消", "Canceled internally"),
}
SYSTEM = "Auto Created"
#: Payment methods paid at checkout, with a real time (the rest are entered
#: by hand with a date).
ONLINE = {"stripe"}
STOCK_ISSUES = ("does not have enough quantity", "delayed for arrival")
#: Lead-time buckets, in days: (label, English label, upper bound).
LEAD_BUCKETS = [
    ("≤1 天", "≤1 day", 1), ("1–2 天", "1–2 days", 2), ("2–3 天", "2–3 days", 3), ("3–5 天", "3–5 days", 5),
    ("5–7 天", "5–7 days", 7), ("7–14 天", "7–14 days", 14), (">14 天", ">14 days", None),
]
CANCELED = {ep.ORDER_CANCELED, ep.ORDER_UNPAID_TIMEOUT, ep.ORDER_REJECTED}
#: The lead's stages: key → ((label, from → to), the same in English).
STAGES = {
    "release": (("下发仓库", "可发货 → 仓库收到出库单"), ("Release", "Ready → warehouse gets the outbound order")),
    "queue": (("等待分配", "仓库收到 → 开始分配库存"), ("Queue", "Warehouse gets it → allocation starts")),
    "pick": (("分配拣货", "开始分配 → 拣货完成"), ("Pick", "Allocation starts → picked")),
    "ship": (("拣货到出库", "拣货完成 → 出库"), ("Ship", "Picked → shipped out")),
}
#: How far below the amount payments may fall and still count as paid.
PAID_TOLERANCE = 0.01
NOT_RELEASED = ("未下发仓库", "Not released")


def labels(names: dict[str, tuple[str, str]]) -> dict[str, str]:
    """key → label in the request's language."""
    return {k: tr(*v) for k, v in names.items()}


@dataclass
class Fact:
    o: Order
    channel: str
    day: date
    outcome: str
    cancel_reason: str = ""
    canceled_by: str = ""
    canceled_at: Optional[datetime] = None
    paid: bool = False
    paid_at: Optional[datetime] = None  # when the payments first covered the amount
    pay_method: str = ""
    collected: float = 0  # net of refunds
    partial: bool = False  # some paid, not all
    refunded: float = 0
    audited_at: Optional[datetime] = None
    ready_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    released_at: Optional[datetime] = None  # WMS
    allocated_at: Optional[datetime] = None
    picked_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None
    wms_number: str = ""
    wms_status: str = ""
    lead_days: Optional[float] = None
    stages: Optional[dict[str, float]] = None
    touched_by: list[str] = field(default_factory=list)  # staff who changed a self order
    price_changed: bool = False
    stock_issue: str = ""


def _days(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 86400


def staff_accounts(orders: list[Order]) -> set[str]:
    """Everyone who created an order that wasn't placed at checkout, or
    audited one: the people inside, as opposed to customers."""
    staff = set()
    for o in orders:
        if not o.is_pfa_order and o.creator:
            staff.add(o.creator)
        for e in o.events:
            if e.description.startswith("Audit the order"):
                staff.add(e.operator)
    staff.discard(SYSTEM)
    staff.discard("")
    return staff


def channel_of(o: Order, staff: set[str]) -> str:
    if o.quote_number:
        return "quote"
    if o.is_pfa_order and o.creator not in staff:
        return "self"
    return "staff"


def fact(o: Order, staff: set[str], tz: ZoneInfo, settings: Settings) -> Fact:
    f = Fact(o=o, channel=channel_of(o, staff), day=o.created_at.astimezone(tz).date(), outcome="open")
    created = o.created_at
    if o.status == ep.ORDER_COMPLETED:
        f.outcome = "completed"
    elif o.status in CANCELED:
        f.outcome = "canceled"
        cancel = o.first("Cancel the order")
        f.canceled_at = cancel.at if cancel else None
        f.canceled_by = cancel.operator if cancel else ""
        if o.status == ep.ORDER_UNPAID_TIMEOUT or f.canceled_by == SYSTEM:
            f.cancel_reason = "timeout"
        elif f.canceled_by and f.canceled_by not in staff and f.canceled_by in (o.creator, o.user_name, o.contact):
            f.cancel_reason = "customer"
        else:
            f.cancel_reason = "internal"

    collected = [p for p in o.payments if not p.refund and p.ok]
    f.refunded = sum(p.amount for p in o.payments if p.refund and p.ok)
    f.collected = round(sum(p.amount for p in collected) - f.refunded, 2)
    f.pay_method = " + ".join(dict.fromkeys(p.method for p in collected if p.method))
    # A payment can cover part of the order (a store-credit Fund Balance, say).
    # Paid Up can also be a few cents short of the amount.
    f.paid = (o.invoice_status == "Paid Up" or (o.amount > 0 and f.collected >= o.amount - PAID_TOLERANCE)
              or (o.amount > 0 and o.paid_amount >= o.amount - PAID_TOLERANCE))
    f.partial = not f.paid and f.collected > 0
    timed = [p for p in collected if p.at]
    if f.paid and timed:
        running = 0.0
        for p in timed:
            running += p.amount
            if running >= o.amount - PAID_TOLERANCE:
                f.paid_at = p.at
                break
        else:
            f.paid_at = timed[-1].at  # Paid Up while the records fall short

    audit = o.first("Audit the order")
    f.audited_at = audit.at if audit else None
    if o.term == "Prepaid":
        if f.paid:
            ready = f.paid_at or f.audited_at or created
        elif o.status == ep.ORDER_COMPLETED and timed:
            ready = timed[-1].at  # shipped short of full payment
        else:
            ready = None
    else:
        ready = f.audited_at or created
    f.ready_at = max(ready, created) if ready else None

    done = o.first("Change the order status to 【Completed】")
    f.completed_at = o.completed_at or (done.at if done else None)
    if o.shipments:
        last = o.shipments[-1]
        f.wms_number, f.wms_status = last.number, last.status_name
        f.released_at = min((s.released_at for s in o.shipments if s.released_at), default=None)
        f.allocated_at = min((s.allocated_at for s in o.shipments if s.allocated_at), default=None)
        if all(s.picked_at for s in o.shipments):
            f.picked_at = max(s.picked_at for s in o.shipments)
        if all(s.shipped_at for s in o.shipments):
            f.shipped_at = max(s.shipped_at for s in o.shipments)
    out = f.shipped_at or f.completed_at
    if f.outcome == "completed" and out and f.ready_at:
        if f.ready_at > out:
            # Payment recorded after it shipped (a check entered later): it
            # could ship once audited.
            f.ready_at = min(f.audited_at or created, out)
        f.lead_days = max(0.0, _days(f.ready_at, out))
        if f.shipped_at and f.released_at and f.allocated_at and f.picked_at:
            # Each stage starts where the last ended, so they add up to the lead.
            t, f.stages = f.ready_at, {}
            for key, at in (("release", f.released_at), ("queue", f.allocated_at),
                            ("pick", f.picked_at), ("ship", f.shipped_at)):
                end_ = max(t, at)
                f.stages[key] = _days(t, end_)
                t = end_

    if f.channel == "self":
        f.touched_by = sorted({
            e.operator for e in o.events
            if e.operator in staff and not e.description.startswith(("Cancel the order", "Audit the order"))
        })
    f.price_changed = any(e.description.startswith("Change the price") for e in o.events)
    issue = next((e.description for e in o.events if any(s in e.description for s in STOCK_ISSUES)), "")
    f.stock_issue = issue
    return f


def _pct(part: float, whole: float) -> Optional[float]:
    return round(part / whole, 4) if whole else None


def _quantile(values: list[float], q: float) -> Optional[float]:
    if not values:
        return None
    v = sorted(values)
    i = (len(v) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (i - lo), 2)


def _money(fs: list[Fact]) -> dict:
    amount = sum(f.o.amount for f in fs)
    return {
        "amount": round(amount, 2),
        "aov": round(amount / len(fs), 2) if fs else None,
        "margin": _pct(sum(f.o.gross_profit for f in fs), amount),
        "freight_share": _pct(sum(f.o.freight for f in fs), amount),
    }


def _outcomes(fs: list[Fact]) -> dict:
    n = Counter(f.outcome for f in fs)
    closed = n["completed"] + n["canceled"]
    reasons = Counter(f.cancel_reason for f in fs if f.outcome == "canceled")
    completed = [f for f in fs if f.outcome == "completed"]
    leads = [f.lead_days for f in completed if f.lead_days is not None]
    return {
        "orders": len(fs),
        "completed": n["completed"],
        "canceled": n["canceled"],
        "open": n["open"],
        "completion_rate": _pct(n["completed"], closed),
        "paid": sum(1 for f in fs if f.paid),
        "paid_rate": _pct(sum(1 for f in fs if f.paid), len(fs)),
        "cancel_reasons": {k: reasons.get(k, 0) for k in CANCEL_REASONS},
        "customers": len({f.o.customer_id for f in fs}),
        "created": _money(fs),
        "done": _money(completed),
        "lead_median": _quantile(leads, 0.5),
        "lead_p90": _quantile(leads, 0.9),
    }


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _series(fs: list[Fact], start: date, end: date, step: str) -> list[dict]:
    keys: list[date] = []
    d = _week(start) if step == "week" else start
    while d <= end:
        keys.append(d)
        d += timedelta(days=7 if step == "week" else 1)
    buckets: dict[date, list[Fact]] = defaultdict(list)
    for f in fs:
        buckets[_week(f.day) if step == "week" else f.day].append(f)
    out = []
    for k in keys:
        b = buckets.get(k, [])
        n = Counter(f.outcome for f in b)
        out.append({
            "day": k,
            "channels": {c: sum(1 for f in b if f.channel == c) for c in CHANNELS},
            "total": len(b),
            "completed": n["completed"], "canceled": n["canceled"], "open": n["open"],
            "completion_rate": _pct(n["completed"], n["completed"] + n["canceled"]),
            "amount_done": round(sum(f.o.amount for f in b if f.outcome == "completed"), 2),
            "customers": len({f.o.customer_id for f in b}),
            "new_customers": 0,  # filled in by the caller
        })
    return out


def _lead_buckets(leads: list[float]) -> list[dict]:
    counts = Counter(next(label for label, _, hi in LEAD_BUCKETS if hi is None or v <= hi) for v in leads)
    return [{"label": tr(label, en), "count": counts.get(label, 0)} for label, en, _ in LEAD_BUCKETS]


def _fulfillment(fs: list[Fact], settings: Settings, tz: ZoneInfo) -> dict:
    done = [f for f in fs if f.outcome == "completed" and f.lead_days is not None]
    leads = [f.lead_days for f in done]
    on_target = sum(1 for v in leads if v <= settings.ship_days_target)
    with_date = [f for f in done if f.o.ship_date]
    met = sum(1 for f in with_date if (f.shipped_at or f.completed_at).astimezone(tz).date() <= f.o.ship_date)
    staged = [f for f in done if f.stages]

    def group(key) -> list[dict]:
        groups: dict[str, list[float]] = defaultdict(list)
        for f in done:
            groups[key(f) or "—"].append(f.lead_days)
        return sorted(
            ({"name": k, "orders": len(v), "median": _quantile(v, 0.5), "p90": _quantile(v, 0.9),
              "on_target": _pct(sum(1 for x in v if x <= settings.ship_days_target), len(v))}
             for k, v in groups.items()),
            key=lambda g: -g["orders"],
        )

    return {
        "orders": len(done),
        "median": _quantile(leads, 0.5),
        "p90": _quantile(leads, 0.9),
        "mean": round(sum(leads) / len(leads), 2) if leads else None,
        "on_target": _pct(on_target, len(leads)),
        "target_days": settings.ship_days_target,
        "ship_date_met": _pct(met, len(with_date)),
        "ship_date_orders": len(with_date),
        "buckets": _lead_buckets(leads),
        "by_channel": [{**g, "label": tr(*CHANNELS[g["name"]]) if g["name"] in CHANNELS else g["name"]}
                       for g in group(lambda f: f.channel)],
        "by_warehouse": group(lambda f: f.o.warehouse),
        "by_transport": group(lambda f: f.o.transport),
        "stock_issues": sum(1 for f in fs if f.stock_issue),
        "from_wms": sum(1 for f in done if f.shipped_at),
        "staged": len(staged),
        "stages": [
            {"key": k, "label": tr(zh[0], en[0]), "span": tr(zh[1], en[1]),
             "median": _quantile(v := [f.stages[k] for f in staged], 0.5), "p90": _quantile(v, 0.9),
             "mean": round(sum(v) / len(v), 2) if v else None}
            for k, (zh, en) in STAGES.items()
        ],
    }


def _customers(facts: list[Fact], start: date, end: date, as_of: date, settings: Settings, tz: ZoneInfo) -> tuple[dict, list[dict], dict[str, date]]:
    """Lifetime per customer (every counted order ever), plus the range's view."""
    by: dict[str, list[Fact]] = defaultdict(list)
    for f in facts:
        by[f.o.customer_id].append(f)
    rows, first_day = [], {}
    window = settings.repurchase_days
    cohort = repurchased = 0
    gaps: list[float] = []
    multi = with_done = migrated = sales_first = 0
    for cid, fs in by.items():
        fs.sort(key=lambda f: f.o.created_at)
        first_day[cid] = fs[0].day
        done = [f for f in fs if f.outcome == "completed"]
        in_range = [f for f in fs if start <= f.day <= end]
        for a, b in zip(done, done[1:]):
            gaps.append(_days(a.o.created_at, b.o.created_at))
        # Repurchase cohort: first completed order created in range and at
        # least `window` days ago.
        if done and start <= done[0].day <= end and done[0].day <= as_of - timedelta(days=window):
            cohort += 1
            if any(_days(done[0].o.created_at, f.o.created_at) <= window for f in done[1:]):
                repurchased += 1
        if any(start <= f.day <= end for f in done):
            with_done += 1
            if len(done) >= 2:
                multi += 1
        if fs[0].channel != "self":
            sales_first += 1
            if any(f.channel == "self" for f in fs[1:]):
                migrated += 1
        if not in_range:
            continue
        last = fs[-1]
        rows.append({
            "customer_id": cid,
            "customer": last.o.customer,
            "code": last.o.customer_code,
            "state": last.o.state,
            "city": last.o.city,
            "first_order": fs[0].day,
            "first_channel": fs[0].channel,
            "last_order": last.day,
            "days_since_last": (as_of - last.day).days,
            "orders": len(fs),
            "completed": len(done),
            "canceled": sum(1 for f in fs if f.outcome == "canceled"),
            "open": sum(1 for f in fs if f.outcome == "open"),
            "amount_done": round(sum(f.o.amount for f in done), 2),
            "channels": {c: sum(1 for f in fs if f.channel == c) for c in CHANNELS},
            "orders_in_range": len(in_range),
            "new_in_range": start <= fs[0].day <= end,
            "repeat": len(done) >= 2,
        })
    rows.sort(key=lambda r: (-r["amount_done"], -r["orders"]))
    active = len(rows)
    new = sum(1 for r in rows if r["new_in_range"])
    summary = {
        "active": active,
        "new": new,
        "returning": active - new,
        "with_completed": with_done,
        "repeat": multi,
        "repeat_share": _pct(multi, with_done),
        "window_days": window,
        "cohort": cohort,
        "repurchased": repurchased,
        "repurchase_rate": _pct(repurchased, cohort),
        "gap_median": _quantile(gaps, 0.5),
        "sales_first": sales_first,
        "migrated": migrated,
        "migrated_rate": _pct(migrated, sales_first),
    }
    return summary, rows, first_day


def _order_row(f: Fact, now: datetime, tz: ZoneInfo) -> dict:
    o = f.o
    local = lambda t: t.astimezone(tz).replace(tzinfo=None).isoformat(timespec="minutes") if t else None  # noqa: E731
    waiting = None
    if f.outcome == "open" and f.ready_at:
        waiting = round(_days(f.ready_at, now), 1)
    return {
        "id": o.id, "number": o.number, "customer": o.customer, "customer_id": o.customer_id, "state": o.state,
        "channel": f.channel, "quote_number": o.quote_number, "creator": o.creator, "rep": o.rep,
        "status": o.status_name, "outcome": f.outcome,
        "cancel_reason": f.cancel_reason, "canceled_by": f.canceled_by,
        "term": o.term, "transport": o.transport, "warehouse": o.warehouse,
        "amount": o.amount, "margin": _pct(o.gross_profit, o.amount), "freight": o.freight, "pieces": o.pieces,
        "paid": f.paid, "partial": f.partial, "collected": f.collected, "pay_method": f.pay_method,
        "refunded": f.refunded,
        "created_at": local(o.created_at), "paid_at": local(f.paid_at), "ready_at": local(f.ready_at),
        "completed_at": local(f.completed_at), "canceled_at": local(f.canceled_at),
        "released_at": local(f.released_at), "picked_at": local(f.picked_at), "shipped_at": local(f.shipped_at),
        "wms_number": f.wms_number, "wms_status": f.wms_status,
        "ship_date": o.ship_date, "pay_by": o.pay_by,
        "lead_days": round(f.lead_days, 2) if f.lead_days is not None else None,
        "waiting_days": waiting,
        "age_hours": round(_days(o.created_at, now) * 24, 1),
        "touched_by": f.touched_by, "price_changed": f.price_changed, "stock_issue": f.stock_issue,
        "external": f"{o.external_corp} {o.external_number}".strip(),
    }


def compute(
    snapshot: Snapshot,
    settings: Settings,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> dict:
    tz = ZoneInfo(settings.timezone)
    now = snapshot.pulled_at
    as_of = now.astimezone(tz).date()
    start = start or settings.launch_date
    end = end or as_of
    if end < start:
        start, end = end, start

    staff = staff_accounts(snapshot.orders)
    every = [fact(o, staff, tz, settings) for o in snapshot.orders]
    tests = [f for f in every if settings.is_test(f.o.customer)]
    excluded = [f for f in every if not settings.is_test(f.o.customer) and settings.is_excluded(f.o.customer)]
    counted = [f for f in every if not settings.is_test(f.o.customer) and not settings.is_excluded(f.o.customer)]
    fs = [f for f in counted if start <= f.day <= end]

    customers, customer_rows, first_day = _customers(counted, start, end, as_of, settings, tz)
    step = "week" if (end - start).days > 70 else "day"
    series = _series(fs, start, end, "day")
    weeks = _series(fs, start, end, "week")
    for s, key in ((series, lambda d: d), (weeks, _week)):
        new = Counter(key(d) for d in first_day.values() if start <= d <= end)
        for row in s:
            row["new_customers"] = new.get(row["day"], 0)

    self_fs = [f for f in fs if f.channel == "self"]
    funnel = {
        "placed": len(self_fs),
        "paid": sum(1 for f in self_fs if f.paid),
        "completed": sum(1 for f in self_fs if f.outcome == "completed"),
        "open": sum(1 for f in self_fs if f.outcome == "open"),
        "touched": sum(1 for f in self_fs if f.touched_by),
        "touched_rate": _pct(sum(1 for f in self_fs if f.touched_by), len(self_fs)),
        # Online payments carry a real time; check / wire only a date.
        "online_paid": len(online := [f for f in self_fs if f.paid_at and f.pay_method.lower() in ONLINE]),
        "online_pay_hours_median": _quantile([max(0.0, _days(f.o.created_at, f.paid_at) * 24) for f in online], 0.5),
        "offline_pay_days_median": _quantile(
            [max(0.0, _days(f.o.created_at, f.paid_at)) for f in self_fs
             if f.paid_at and f.pay_method.lower() not in ONLINE], 0.5),
        "methods": Counter(f.pay_method or tr("（无付款记录）", "(no payment record)") for f in self_fs if f.paid).most_common(),
    }

    # What needs a person now, whatever the range — orders since launch; the
    # older ones left open are only counted.
    open_now = [f for f in counted if f.outcome == "open" and f.day >= settings.launch_date]
    stale_open = sum(1 for f in counted if f.outcome == "open" and f.day < settings.launch_date)
    backlog = [f for f in open_now if f.ready_at and _days(f.ready_at, now) > settings.backlog_days]
    unpaid = [f for f in open_now if f.o.term == "Prepaid" and not f.paid]
    # Where the orders that could ship are now: not yet released, or the WMS's status.
    pipeline = Counter(f.wms_status or tr(*NOT_RELEASED) for f in open_now if f.ready_at)
    by_creator = Counter(f.o.creator or "—" for f in fs if f.channel != "self")
    states = Counter(f.o.state or "—" for f in fs)

    return {
        "run": {
            "pulled_at": snapshot.pulled_at, "as_of": as_of, "requests": snapshot.requests,
            "warnings": [saved(w, live.WARNINGS) for w in snapshot.warnings], "payments_read": snapshot.payments_read, "wms_read": snapshot.wms_read,
            "total": len(snapshot.orders), "login_corp": snapshot.login_corp,
        },
        "range": {"start": start, "end": end, "step": step, "launch": settings.launch_date,
                  "days": (end - start).days + 1, "timezone": settings.timezone,
                  "backlog_days": settings.backlog_days},
        "channels": labels(CHANNELS),
        "outcomes": labels(OUTCOMES),
        "cancel_reasons": labels(CANCEL_REASONS),
        "excluded": {"tests": sum(1 for f in tests if start <= f.day <= end),
                     "customers": sum(1 for f in excluded if start <= f.day <= end)},
        "summary": {
            **_outcomes(fs),
            "by_channel": {c: _outcomes([f for f in fs if f.channel == c]) for c in CHANNELS},
            "sales_entered": sum(1 for f in fs if f.channel != "self"),
            "self_share": _pct(len(self_fs), len(fs)),
            "per_day": round(len(fs) / ((end - start).days + 1), 2),
        },
        "series": series,
        "weeks": weeks,
        "funnel": funnel,
        "fulfillment": _fulfillment(fs, settings, tz),
        "customers": customers,
        "customer_rows": customer_rows,
        "orders": [_order_row(f, now, tz) for f in sorted(fs, key=lambda f: f.o.created_at, reverse=True)],
        "backlog": [_order_row(f, now, tz) for f in sorted(backlog, key=lambda f: f.ready_at)],
        "unpaid": [_order_row(f, now, tz) for f in sorted(unpaid, key=lambda f: f.o.created_at)],
        "stale_open": stale_open,
        "pipeline": pipeline.most_common(),
        "by_creator": by_creator.most_common(),
        "by_state": states.most_common(15),
    }
