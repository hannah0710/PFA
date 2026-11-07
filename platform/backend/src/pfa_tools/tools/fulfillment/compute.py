"""One pull + settings + the arrived list → everything the pages and exports show.

The result is plain JSON-able dicts, the API's response as is.
"""

from datetime import date, timedelta
from typing import Optional

from pfa_tools.core.i18n import saved, tr
from pfa_tools.tools.fulfillment import arrived as arrived_mod
from pfa_tools.tools.fulfillment import classify as classify_mod
from pfa_tools.tools.fulfillment import containers as containers_mod
from pfa_tools.tools.fulfillment import pickup as pickup_mod
from pfa_tools.tools.fulfillment import scope
from pfa_tools.tools.fulfillment.classify import A, B, C
from pfa_tools.tools.fulfillment.containers import PARTIAL, READY, WAITING
from pfa_tools.tools.fulfillment.models import Order, Snapshot
from pfa_tools.tools.fulfillment.settings import Settings
from pfa_tools.tools.fulfillment.sources import live

#: A C line's state and a C order's status: (Chinese, English). The `_zh`
#: fields carry the label in the request's language.
STATE_ZH = {
    containers_mod.LINE_COVERED: ("已到柜可满足", "Covered by arrived containers"),
    containers_mod.LINE_NOT_ARRIVED: ("柜子未到", "Container not arrived"),
    containers_mod.LINE_SHORT_LOCKED: ("锁定数量不足", "Not enough locked"),
    containers_mod.LINE_NO_LOCK: ("没有锁在途", "Nothing locked in transit"),
    containers_mod.LINE_BY_ITEM: ("已到柜（按货号，需锁货）", "Arrived (matched by item, needs locking)"),
}
STATUS_ZH = {
    READY: ("已到柜，可整单履约", "Arrived, whole order can ship"),
    PARTIAL: ("部分已到，仍在等其他柜", "Partly arrived, waiting on other containers"),
    WAITING: ("所需柜子都未到", "None of its containers arrived"),
}


def _d(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if value else None


def _cases(quantity: float, case_pack: float) -> Optional[float]:
    return round(quantity / case_pack, 2) if case_pack else None


def _items(o: Order) -> list[dict]:
    """The order's SKUs: pieces, case pack, cases (None when no case pack)."""
    return [
        {"item": l.item, "name": l.name, "quantity": l.quantity, "case_pack": l.case_pack,
         "cases": _cases(l.quantity, l.case_pack)}
        for l in o.lines
    ]


def _order(o: Order, as_of: date, settings: Settings, tier: str = "") -> dict:
    items = _items(o)
    return {
        "number": o.number, "agent_no": o.agent_no, "id": o.id,
        "ship_date": _d(o.ship_date), "cancel_date": _d(o.cancel_date),
        "overdue_days": (as_of - o.ship_date).days if o.ship_date and o.ship_date < as_of else 0,
        "past_cancel": bool(o.cancel_date and o.cancel_date < as_of),
        "customer": o.customer, "big_customer": scope.is_big_customer(o.customer, settings),
        "rep": o.rep, "corp": o.external_corp or o.corp, "po_number": o.po_number,
        "pieces": o.quantity, "pallets": o.pallets, "amount": o.amount,
        "arrival_status": o.arrival_status, "note": o.note, "tier": tier,
        "order_status": o.status or "Confirmed", "wait_audit": o.wait_audit,
        "line": pickup_mod.order_line(o, as_of),
        "items": items,
        "cases": round(sum(i["cases"] or 0 for i in items), 2),
        #: False when a line has no case pack, so `cases` leaves it out.
        "cases_complete": all(i["cases"] is not None for i in items),
    }


def compute(
    snapshot: Snapshot,
    settings: Settings,
    arrived_text: str = "",
    window_days: Optional[int] = None,
    previous: Optional[Snapshot] = None,
) -> dict:
    as_of = snapshot.as_of
    window = window_days or settings.window_days
    orders, excluded = scope.in_scope(snapshot.orders, as_of, settings, window)
    by_no = {o.number: o for o in orders}
    names = {l.item: l.name for o in snapshot.orders for l in o.lines}

    classified = classify_mod.classify(orders)
    arrived = arrived_mod.parse(arrived_text, as_of.year)
    stale_before = date.fromordinal(as_of.toordinal() - settings.stale_eta_days)
    matched = containers_mod.match(
        orders, classified, snapshot.container_locks, snapshot.incoming, arrived, as_of, stale_before,
        settings.eta_grace_days, snapshot.transit,
    )
    rows = pickup_mod.plan(orders, matched, settings, as_of)

    # --- view 1: can ship from stock now (A, and B once locked) ---------------
    ready_now = []
    for o in orders:
        tier = classified.tier[o.number]
        if tier not in (A, B):
            continue
        item = _order(o, as_of, settings, tier)
        item["needs_lock"] = tier == B
        # A Wait Auditing order can only be locked once it's confirmed.
        item["lock_note"] = tr("需确认后再锁货", "Lock once confirmed") if o.wait_audit and tier == B else ""
        # B: the lines to lock from unlocked stock first.
        item["to_lock"] = [
            {"item": s.item, "name": names.get(s.item, ""), "quantity": s.quantity,
             "lock_on_hand": s.lock_on_hand, "from_free": s.from_free}
            for (n, _), s in classified.lines.items() if n == o.number and s.from_free > 0
        ]
        for i in item["items"]:
            s = classified.lines.get((o.number, i["item"]))
            i["lock_on_hand"] = s.lock_on_hand if s else 0.0
            i["from_free"] = s.from_free if s else 0.0
        ready_now.append(item)
    ready_now.sort(key=lambda x: (
        0 if x["overdue_days"] else 1, x["ship_date"] or "9999",
        0 if x["big_customer"] else 1, x["cancel_date"] or "9999", -x["amount"],
    ))

    # --- view 2: pickup order ------------------------------------------------
    contents = _contents(snapshot, matched, names, classified)
    pickup = []
    for r in rows:
        pickup.append({
            "seq": r.seq, "kind": r.kind, "key": r.key, "container": r.container,
            "loading_order": r.loading_order, "eta": _d(r.eta), "eta_passed": r.eta_passed,
            "arrived_on": _d(r.arrived_on), "orders": len(r.orders), "overdue": r.overdue,
            "customers": [{"name": c.name, "orders": c.orders, "earliest_ship": _d(c.earliest_ship)} for c in r.customers],
            "earliest_ship": _d(r.earliest_ship), "earliest_big_cancel": _d(r.earliest_big_cancel),
            "new_ready": r.new_ready, "new_ready_count": len(r.new_ready), "cumulative": r.cumulative,
            "past_cancel": r.past_cancel,
            "order_lines": [
                pickup_mod.order_line(by_no[n], as_of)
                + (tr(" 【按货号匹配，需锁货】", " [matched by item, needs locking]") if (n, r.key) in matched.by_item else "")
                for n in r.orders
            ],
            "waiting_orders": r.waiting_orders,
            "contents": contents.get(r.key, []),
            # What's in a container nobody waits on — why it isn't urgent.
            "contents_text": tr("；", "; ").join(
                f"{c['item']} {c['quantity']:,.0f} " + tr("件", "pcs")
                + (tr(" · 客户订单 ", " · customer order ") + c["customer_order"] if c.get("customer_order") else "")
                for c in contents.get(r.key, [])[:3] if c.get("quantity")
            ) + (tr("；…", "; …") if len(contents.get(r.key, [])) > 3 else ""),
        })

    # --- view 3: C orders, gaps and anomalies --------------------------------
    c_orders = []
    for o in orders:
        if classified.tier[o.number] != C:
            continue
        item = _order(o, as_of, settings, C)
        item["status"] = matched.status.get(o.number, WAITING)
        item["status_zh"] = tr(*STATUS_ZH[item["status"]])
        item["lines"] = []
        for lm in matched.lines_of(o.number):
            item["lines"].append({
                "item": lm.item, "name": names.get(lm.item, ""), "remaining": lm.remaining,
                "locked": lm.locked, "state": lm.state, "state_zh": tr(*STATE_ZH[lm.state]),
                "containers": [matched.containers[k].label() for k in lm.containers],
                "arrived": [matched.containers[k].label() for k in lm.arrived],
                "stale": [matched.containers[k].label() for k in lm.stale],
                "by_item": [
                    {"container": matched.containers[k].label(), "pieces": q} for k, q in lm.by_item.items()
                ],
                "alternatives": [
                    {"container": a.container, "unlocked": a.unlocked, "eta": _d(a.eta)}
                    for a in containers_mod.alternatives(lm, matched, snapshot.incoming)
                ] if lm.state not in containers_mod.COVERED else [],
            })
        c_orders.append(item)
    c_orders.sort(key=lambda x: (
        {READY: 0, PARTIAL: 1, WAITING: 2}[x["status"]], x["ship_date"] or "9999", x["number"],
    ))

    stale_locks = []
    for lock in snapshot.container_locks:
        if lock.order_number in by_no and lock.eta and lock.eta < stale_before:
            stale_locks.append({
                "order": lock.order_number, "item": lock.item, "quantity": lock.quantity,
                "eta": _d(lock.eta), "container": lock.container, "loading_order": lock.loading_order,
                "shipment": lock.shipment, "status": lock.status,
            })

    later_locked = [_order(o, as_of, settings, A) for o in _later_locked(snapshot, as_of, settings, window)]

    tiers = list(classified.tier.values())
    statuses = list(matched.status.values())
    return {
        "run": {
            "warehouse": snapshot.warehouse, "pulled_at": snapshot.pulled_at.isoformat(),
            "as_of": _d(as_of), "source": snapshot.source, "horizon_days": snapshot.horizon_days,
            "requests": snapshot.requests, "warnings": [saved(w, live.WARNINGS) for w in snapshot.warnings],
        },
        "window_days": window,
        "sort": settings.pickup_sort,
        "arrived": {
            "mode": matched.mode, "entries": len(arrived.entries),
            "errors": [{"line": n, "text": t} for n, t in arrived.errors],
            "unmatched": [e.text for e in matched.unmatched_entries],
            "count": sum(1 for c in matched.containers.values() if c.arrived),
            "grace_days": settings.eta_grace_days,
        },
        "summary": {
            "orders": len(orders), "excluded": {scope.reason_label(k): n for k, n in excluded.items()},
            "A": tiers.count(A), "B": tiers.count(B), "C": tiers.count(C),
            "ready": statuses.count(READY), "partial": statuses.count(PARTIAL), "waiting": statuses.count(WAITING),
            "overdue_now": sum(1 for x in ready_now if x["overdue_days"]),
            "containers": sum(1 for r in rows if r.kind == pickup_mod.KIND_PICK),
            "past_cancel": sorted({n for r in rows for n in r.past_cancel}),
            "stale_locks": len(stale_locks),
            "wait_audit": sum(1 for o in orders if o.wait_audit),
            "wait_audit_by_item": len({n for n, _ in matched.by_item if by_no[n].wait_audit}),
            "wait_audit_big_only": settings.wait_audit_big_customers_only,
            "later_locked": len(later_locked),
        },
        "ready_now": ready_now,
        "later_locked": later_locked,
        "pickup": pickup,
        "c_orders": c_orders,
        "anomalies": {
            "stale_locks": stale_locks,
            "status_mismatch": [
                {"order": n, "header": h, "tier": t} for n, h, t in classified.status_mismatch
            ],
        },
        "diff": _diff(snapshot, previous, as_of, settings),
    }


def _later_locked(snapshot: Snapshot, as_of: date, settings: Settings, window: int) -> list[Order]:
    """Confirmed orders shipping after the window with every line locked on
    hand: nothing to do for them yet, but they could ship now. Those in the
    pull past this run's window, and those past the pull's own horizon."""
    until = as_of + timedelta(days=window)
    found = [
        o for o in snapshot.orders
        if scope.why_out(o, as_of, settings, window) == scope.OUT_BEYOND_WINDOW
        and not o.wait_audit and o.lines and all(l.short == 0 for l in o.lines)
    ] + [o for o in snapshot.later_locked if o.ship_date and o.ship_date > until]
    # Same customer exclusions as the window's own orders.
    return sorted(
        (o for o in found if scope.why_out(o, as_of, settings, (o.ship_date - as_of).days) is None),
        key=lambda o: (o.ship_date, o.number),
    )


def _contents(snapshot: Snapshot, matched, names: dict, classified) -> dict[str, list[dict]]:
    """Per arrived container: each product on it, how much is locked, how much
    isn't, and how much is locked to this run's C orders."""
    out: dict[str, dict[str, dict]] = {}
    seen: set = set()
    # The container's own lines (every SKU on it) when the pull has them.
    listed: set = set()
    for t in snapshot.transit:
        key = containers_mod.container_key(t.container, t.loading_order)
        if key not in matched.containers or not matched.containers[key].arrived or not t.lines:
            continue
        listed.add(key)
        for l in t.lines:
            out.setdefault(key, {})[l.product_id or l.item] = {
                "item": l.item, "name": l.name or names.get(l.item, ""), "quantity": l.pieces,
                "locked": l.locked, "unlocked": l.unlocked, "to_c_orders": 0.0,
                "customer_order": l.customer_order,
            }
    for row in snapshot.incoming:
        key = containers_mod.container_key(row.container, row.loading_order)
        if key not in matched.containers or not matched.containers[key].arrived or key in listed:
            continue
        ident = (key, row.product_id, row.shipment)
        if ident in seen:  # rows repeat per shipment — count each once
            continue
        seen.add(ident)
        entry = out.setdefault(key, {}).setdefault(row.product_id, {
            "item": row.item, "name": names.get(row.item, ""), "quantity": 0.0,
            "locked": 0.0, "unlocked": 0.0, "to_c_orders": 0.0,
        })
        entry["quantity"] += row.quantity
        entry["locked"] += row.quantity_locked
        entry["unlocked"] += row.unlocked
    in_scope = set(classified.tier)
    for lock in snapshot.container_locks:
        key = containers_mod.container_key(lock.container, lock.loading_order)
        if key not in matched.containers or lock.order_number not in in_scope:
            continue
        entry = out.setdefault(key, {}).setdefault(lock.product_id or lock.item, {
            "item": lock.item, "name": names.get(lock.item, ""), "quantity": None,
            "locked": None, "unlocked": None, "to_c_orders": 0.0,
        })
        entry["to_c_orders"] += lock.quantity
    # Taken by item (unlocked stock this run's C orders would use).
    for lm in matched.lines:
        for key, q in lm.by_item.items():
            entry = out.setdefault(key, {}).setdefault(lm.product_id or lm.item, {
                "item": lm.item, "name": names.get(lm.item, ""), "quantity": None,
                "locked": None, "unlocked": None, "to_c_orders": 0.0,
            })
            entry["to_c_orders"] += q
    return {k: sorted(v.values(), key=lambda e: e["item"]) for k, v in out.items()}


def _diff(current: Snapshot, previous: Optional[Snapshot], as_of: date, settings: Settings) -> dict:
    """Orders in the last pull's window that are neither confirmed nor waiting
    for approval now — shipped, preparing, cancelled or deleted. Worth a look
    before acting on an older list."""
    if previous is None:
        return {"previous": None, "gone": [], "new": 0}
    now = set(current.confirmed_numbers) | set(current.wait_audit_numbers) | {o.number for o in current.orders}
    before = {o.number: o for o in previous.orders}
    gone = [
        _order(o, as_of, settings) for n, o in sorted(before.items()) if n not in now
    ]
    new = len({o.number for o in current.orders} - set(before))
    return {"previous": previous.pulled_at.isoformat(), "gone": gone, "new": new}
