"""The 10-08 browser-script export → a Snapshot.

`mt_ca_orderfirst_<date>.json` (confirmed lock rows + OrderDetails, trimmed)
and `mt_ca_c_eta2_<date>.json` (the containers C lines are locked on, and
in-transit stock per product). Used to check this tool against the manual
run, and to work offline.
"""

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from pfa_tools.integrations.pfa.ids import WAREHOUSE_VERNON
from pfa_tools.tools.fulfillment.models import (
    ContainerLock, Incoming, Line, Order, Snapshot, day, split_order_no,
)


def load(orderfirst: Path, eta: Optional[Path] = None, horizon_days: int = 30) -> Snapshot:
    raw = json.loads(Path(orderfirst).read_text(encoding="utf-8"))
    pulled = datetime.fromisoformat(raw["pulled_at"].replace("Z", "+00:00")).astimezone()

    locks: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in raw.get("confirmed_lock_rows") or []:
        key = (str(row["number"]), str(row["_item"]))
        locks[key][0] += float(row.get("quantityLock") or 0)
        locks[key][1] += float(row.get("quantityExpectedLock") or 0)

    orders = []
    for number, o in (raw.get("orders") or {}).items():
        h = o.get("hdr") or {}
        merged: dict[str, Line] = {}
        for s in o.get("subs") or []:
            item = str(s["item"])
            if item in merged:
                merged[item].quantity += float(s.get("qt") or 0)
                continue
            lock_total, lock_expected = locks[(str(number), item)]
            merged[item] = Line(
                item=item, product_id=s.get("productId") or "", name=s.get("name") or "",
                quantity=float(s.get("qt") or 0), case_pack=float(s.get("rate") or 0),
                lock_total=lock_total, lock_expected=lock_expected, free=float(s.get("free") or 0),
            )
        so, agent = split_order_no(number, h.get("externalNumber"))
        orders.append(Order(
            id=o.get("id") or number, number=so, agent_no=agent,
            ship_date=day(h.get("expectedDate")), cancel_date=day(h.get("cancelDate")),
            customer=h.get("customerName") or "", rep=(h.get("repName") or "").strip(),
            external_corp=h.get("externalCorpName") or "", po_number=h.get("poNumber") or "",
            amount=float(h.get("amount") or 0), pallets=float(h.get("pallets") or 0),
            arrival_status=h.get("arrivalStatusName") or "", note=h.get("bak") or "",
            lines=list(merged.values()),
        ))

    container_locks, incoming = [], []
    if eta:
        e = json.loads(Path(eta).read_text(encoding="utf-8"))
        product_of = {(o.number, l.item): l.product_id for o in orders for l in o.lines}
        for r in e.get("locked_eta") or []:
            container_locks.append(ContainerLock(
                order_number=str(r["order"]), item=str(r["item"]),
                product_id=product_of.get((str(r["order"]), str(r["item"])), ""),
                quantity=float(r.get("qty") or 0), eta=day(r.get("eta")),
                container=r.get("ct") or "", loading_order=r.get("po") or "",
                shipment=r.get("tr") or "", status=r.get("st") or "", transport_type=r.get("tt") or "",
            ))
        for product_id, rows in (e.get("incoming") or {}).items():
            for r in rows:
                incoming.append(Incoming(
                    product_id=product_id, item=str(r.get("item") or ""), eta=day(r.get("d")),
                    quantity=float(r.get("qe") or 0), quantity_locked=float(r.get("ql") or 0),
                    container=r.get("ct") or "", loading_order=r.get("po") or "",
                    shipment=r.get("tr") or "", overdue=r.get("et") == -1,
                ))

    return Snapshot(
        pulled_at=pulled, warehouse="Vernon 2640", warehouse_id=WAREHOUSE_VERNON, source="replay",
        as_of=pulled.date(), horizon_days=horizon_days, orders=orders,
        confirmed_numbers=sorted({o.number for o in orders}),
        container_locks=container_locks, incoming=incoming,
    )
