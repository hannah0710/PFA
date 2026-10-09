"""SKUs that are the same product — one stock pool, one demand line.

RE89212-A (Marshmallow Dream) and 89212-A (Marshmallow Fluff) are
interchangeable: an order for either can ship from either's stock. Judged
apart, one reads as short (482/day, CA ~4 days) while the other sits on tens
of thousands of locked pieces and draws release suggestions. Judged together,
they're one product selling ~555/day.

So each group is merged into a single `ProductRow` before ranking — sales and
every warehouse's stock summed — and the rules run on that. A decision is still
executed in the ERP against a real SKU, so `split_decisions` hands each one back
to the members, from whichever member actually holds that pool at that
warehouse (most first), in whole cases.

Groups must share a case pack; a group whose members don't is left unmerged and
reported, since a case would mean different things on each side.
"""

from typing import Iterable, Sequence

from pfa_tools.tools.restock.models import Decision, ProductRow, WarehouseStock

#: Interchangeable SKUs, first = the one the merged row is labelled by. Add a
#: tuple per new pair.
GROUPS: tuple[tuple[str, ...], ...] = (("RE89212-A", "89212-A"),)

_PREFIX = "merged:"

#: Every numeric per-warehouse field, summed across members.
_STOCK_FIELDS = [
    name
    for name, field in WarehouseStock.model_fields.items()
    if field.annotation is float
]

#: Sales fields summed across members.
_SALES_FIELDS = (
    "qty_wait_confirm",
    "sales_today",
    "sales_past_1d",
    "sales_past_2d",
    "sales_past_7d",
    "sales_past_30d",
    "avg_daily_7d",
    "avg_daily_30d",
)


def merged_id(members: Sequence[ProductRow]) -> str:
    return _PREFIX + "+".join(m.product_id for m in members)


def is_merged(product_id: str) -> bool:
    return product_id.startswith(_PREFIX)


def merge(
    products: Sequence[ProductRow], groups: Sequence[Sequence[str]] = GROUPS
) -> tuple[list[ProductRow], dict[str, list[ProductRow]], list[str]]:
    """(products with each group collapsed into one row, {merged id: members},
    problems worth printing).

    A group with fewer than two members present in this pull is left as is.
    """
    by_sku = {p.sku: p for p in products}
    members_of: dict[str, list[ProductRow]] = {}
    problems: list[str] = []
    replaced: set[str] = set()
    merged_rows: list[ProductRow] = []

    for group in groups:
        members = [by_sku[s] for s in group if s in by_sku]
        if len(members) < 2:
            continue
        packs = {m.case_pack for m in members}
        if len(packs) > 1:
            problems.append(
                f"{' + '.join(m.sku for m in members)} not merged: case packs differ ({sorted(packs)})"
            )
            continue
        row = _merge_rows(members)
        members_of[row.product_id] = members
        replaced.update(m.sku for m in members)
        merged_rows.append(row)

    kept = [p for p in products if p.sku not in replaced]
    return kept + merged_rows, members_of, problems


def _merge_rows(members: Sequence[ProductRow]) -> ProductRow:
    lead = members[0]
    warehouses: dict[str, WarehouseStock] = {}
    for member in members:
        for name, stock in member.warehouses.items():
            into = warehouses.get(name)
            if into is None:
                warehouses[name] = stock.model_copy()
                continue
            for field in _STOCK_FIELDS:
                setattr(into, field, getattr(into, field) + getattr(stock, field))
            into.is_soldout = into.is_soldout and stock.is_soldout

    return lead.model_copy(
        update={
            "product_id": merged_id(members),
            "sku": " + ".join(m.sku for m in members),
            "name": " / ".join(m.name for m in members),
            "name_cn": " / ".join(m.name_cn for m in members),
            "warehouses": warehouses,
            "soldout_warehouses": set.intersection(*(m.soldout_warehouses for m in members)),
            **{f: sum(getattr(m, f) for m in members) for f in _SALES_FIELDS},
        }
    )


def merge_arrivals(arrivals: dict, members_of: dict[str, list[ProductRow]]) -> dict:
    """Shipments keyed by member (`pid|warehouse`) → also under the merged id,
    so R2 sees every inbound shipment of the group."""
    if not members_of:
        return arrivals
    out = dict(arrivals)
    for gid, members in members_of.items():
        for warehouse in {k.split("|", 1)[1] for k in arrivals if k.split("|", 1)[0] in {m.product_id for m in members}}:
            out[f"{gid}|{warehouse}"] = [
                a for m in members for a in arrivals.get(f"{m.product_id}|{warehouse}", [])
            ]
    return out


def merge_region_totals(totals: dict[str, float], members_of: dict[str, list[ProductRow]]) -> dict[str, float]:
    """`pid|region` quantities keyed by member → also summed under the merged
    id (e.g. unconfirmed wholesale orders for either SKU of the group)."""
    if not members_of:
        return totals
    out = dict(totals)
    for gid, members in members_of.items():
        ids = {m.product_id for m in members}
        for key, qty in totals.items():
            pid, region = key.split("|", 1)
            if pid in ids:
                k = f"{gid}|{region}"
                out[k] = out.get(k, 0.0) + qty
    return out


def member_lookup_targets(
    candidates: Iterable[tuple[str, str]], members_of: dict[str, list[ProductRow]]
) -> set[tuple[str, str]]:
    """Arrival lookups are per real product: a merged candidate fans out to
    each member that has expected stock at that warehouse."""
    out: set[tuple[str, str]] = set()
    for product_id, warehouse in candidates:
        members = members_of.get(product_id)
        if members is None:
            out.add((product_id, warehouse))
            continue
        for m in members:
            stock = m.warehouses.get(warehouse)
            if stock is not None and stock.wholesale_expected > 0:
                out.add((m.product_id, warehouse))
    return out


# --- handing decisions back to real SKUs ------------------------------------

#: (action, source_pool) → the WarehouseStock field the decision draws on.
_POOL_FIELD = {
    ("REPLENISH_RETAIL", None): "wholesale_locked_local",
    ("LOCK_STOCK", "on-hand"): "wholesale_saleable",
    ("LOCK_STOCK", "expected"): "wholesale_expected",
    ("LOCK_STOCK", "expected-late"): "wholesale_expected",
    ("RELEASE_LOCK", "locked-local"): "wholesale_locked_local",
    ("RELEASE_LOCK", "locked-transfer"): "wholesale_locked_transfer",
    ("RELEASE_LOCK", "locked-expected"): "wholesale_locked_expected",
    ("CROSS_REGION_TRANSFER", "locked-local"): "wholesale_locked_local",
    ("CROSS_REGION_TRANSFER", "wholesale-saleable"): "wholesale_saleable",
}


def split_decisions(
    decisions: Sequence[Decision],
    members_of: dict[str, list[ProductRow]],
    priority_of,
) -> list[Decision]:
    """Each merged-product decision → one per member SKU it draws on.

    `priority_of(decision)` is read *before* splitting and pinned on each piece,
    since the tier was judged on the merged row. `product_id` stays the merged
    id, so the report keeps the merged description, status and region
    picture; only `sku`, quantity and `source_available` become the member's.
    """
    out: list[Decision] = []
    for d in decisions:
        members = members_of.get(d.product_id)
        if not members:
            out.append(d)
            continue
        tier = priority_of(d)
        field = _POOL_FIELD.get((d.action, d.source_pool))
        case = members[0].case_pack or 1.0
        remaining = d.quantity_cases or 0
        pools = sorted(
            (
                (getattr(m.warehouses.get(d.from_warehouse or ""), field, 0.0) if field else 0.0, i, m)
                for i, m in enumerate(members)
            ),
            key=lambda t: (-t[0], t[1]),
        )
        pieces: list[Decision] = []
        for available, _, member in pools:
            take = min(int(available // case), remaining)
            if take <= 0:
                continue
            remaining -= take
            pieces.append(
                d.model_copy(
                    update={
                        "sku": member.sku,
                        "quantity": float(take * case),
                        "quantity_cases": take,
                        "priority": tier or None,
                        "reason": f"{d.reason} [same product as {_others(member, members)}]",
                        "details": {**d.details, "source_available": available},
                    }
                )
            )
            if remaining == 0:
                break
        out.extend(pieces or [d.model_copy(update={"priority": tier or None})])
    return out


def _others(member: ProductRow, members: Sequence[ProductRow]) -> str:
    return ", ".join(m.sku for m in members if m is not member)

