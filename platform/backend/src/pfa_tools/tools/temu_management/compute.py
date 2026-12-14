"""From a stored pull to what the pages show: per-SKU stock by warehouse and
region, replenishment / transfer suggestions, and how many of each listing
the stock can make.

Regions: warehouses named `NJ…` (NJ(Ethel), NJ(Heller)) are NJ, `CA` is CA.
Any other warehouse the report lists is shown in the breakdown only.

Two retail SKUs of one wholesale product (`X-A`, `X-B`) each report the same
wholesale stock, so per warehouse their retail numbers add up and their
wholesale numbers are taken once (the larger).

Suggestions, per region R (the other one is O), in pieces:
- demand_R = daily sales × R's share (settings), sales from the report;
- low when retail on hand + retail incoming < max(low_days × demand_R,
  min_retail_pcs);
- then the gap up to max(target_days × demand_R, min_retail_pcs) is filled
  from, in order: R's wholesale saleable stock (transfer to e-commerce),
  O's spare stock (cross-region transfer: O's retail above its own target,
  then O's wholesale saleable), R's wholesale incoming (wait for it), and
  what is left is to purchase.
Only SKUs used by a live listing get suggestions; the rest are shown as is.
"""

import math
from collections import defaultdict
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management.settings import Settings
from pfa_tools.tools.temu_management.store import STOCK_FIELDS

REGIONS = ("NJ", "CA")

#: Columns per warehouse / region on the stock page.
RETAIL = ("retail_on_hand", "retail_booking_incoming", "retail_transfer_incoming")
WHOLESALE = ("wholesale_on_hand", "wholesale_incoming", "wholesale_locked", "wholesale_locked_expected")


def region_of(warehouse: str) -> Optional[str]:
    name = warehouse.strip().upper()
    if name.startswith("NJ"):
        return "NJ"
    if name == "CA" or name.startswith("CA("):
        return "CA"
    return None


def _empty() -> dict:
    return {k: 0.0 for k in STOCK_FIELDS}


def _summ(entry: dict) -> dict:
    out = {k: entry.get(k, 0.0) for k in STOCK_FIELDS}
    out["retail_incoming"] = entry.get("retail_booking_incoming", 0.0) + entry.get("retail_transfer_incoming", 0.0)
    return out


def merge_warehouses(stock_rows: list[dict]) -> dict[str, dict[str, dict]]:
    """{sku: {warehouse: numbers}}: retail summed over retail SKUs, wholesale once."""
    out: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(_empty))
    for r in stock_rows:
        cell = out[r["sku"]][r["warehouse"]]
        for k in RETAIL:
            cell[k] += r.get(k) or 0
        for k in WHOLESALE:
            cell[k] = max(cell[k], r.get(k) or 0)
    return {sku: {w: _summ(v) for w, v in whs.items()} for sku, whs in out.items()}


def by_region(warehouses: dict[str, dict]) -> dict[str, dict]:
    regions = {r: _summ(_empty()) for r in REGIONS}
    for name, cell in warehouses.items():
        region = region_of(name)
        if region:
            for k, v in cell.items():
                regions[region][k] += v
    return regions


def _round_case(qty: float, case: Optional[int], cap: float, whole_cases: bool) -> float:
    """qty rounded up to whole cases, never past cap (then whole cases under
    cap, or cap itself when that is less than one case)."""
    qty = min(qty, cap)
    if qty <= 0:
        return 0
    if not whole_cases or not case or case <= 1:
        return math.ceil(qty)
    up = math.ceil(qty / case) * case
    if up <= cap:
        return up
    down = math.floor(cap / case) * case
    return down if down > 0 else math.floor(cap)


def suggest(regions: dict[str, dict], daily: float, case: Optional[int], s: Settings) -> list[dict]:
    actions: list[dict] = []
    shares = s.shares
    spare: dict[str, dict[str, float]] = {}
    for r in REGIONS:
        demand = daily * shares[r]
        target = max(s.target_days * demand, s.min_retail_pcs)
        spare[r] = {
            "retail": max(0.0, regions[r]["retail_on_hand"] - target),
            "wholesale": regions[r]["wholesale_on_hand"],
        }
    for r in REGIONS:
        o = "CA" if r == "NJ" else "NJ"
        demand = daily * shares[r]
        target = max(s.target_days * demand, s.min_retail_pcs)
        floor = max(s.low_days * demand, s.min_retail_pcs)
        have = regions[r]["retail_on_hand"] + regions[r]["retail_incoming"]
        if target < 1 or have >= floor:
            continue
        gap = target - have
        cover = have / demand if demand > 0 else None
        base = {"region": r, "cover_days": cover, "gap": math.ceil(gap)}

        qty = _round_case(gap, case, regions[r]["wholesale_on_hand"], s.whole_cases)
        if qty > 0:
            actions.append({**base, "kind": "to_retail", "qty": qty, "from": r,
                            "text": tr(f"{r} 批发库存转电商 {qty:,.0f} 件", f"Move {qty:,.0f} pcs wholesale → retail in {r}")})
            gap -= qty
        if gap > 0:
            for pool in ("retail", "wholesale"):
                avail = spare[o][pool]
                qty = _round_case(gap, case, avail, s.whole_cases)
                if qty > 0:
                    spare[o][pool] -= qty
                    kind_zh = "电商" if pool == "retail" else "批发"
                    actions.append({**base, "kind": "transfer", "qty": qty, "from": o, "pool": pool,
                                    "text": tr(f"从 {o} 调拨 {qty:,.0f} 件到 {r}（{o} {kind_zh}库存）",
                                               f"Transfer {qty:,.0f} pcs {o} → {r} (from {o} {pool})")})
                    gap -= qty
                if gap <= 0:
                    break
        if gap > 0 and regions[r]["wholesale_incoming"] > 0:
            qty = math.ceil(min(gap, regions[r]["wholesale_incoming"]))
            actions.append({**base, "kind": "incoming", "qty": qty, "from": r,
                            "text": tr(f"{r} 有 {regions[r]['wholesale_incoming']:,.0f} 件批发在途，到货后转电商",
                                       f"{regions[r]['wholesale_incoming']:,.0f} pcs wholesale incoming to {r}; move to retail on arrival")})
            gap -= qty
        if gap > 0:
            qty = math.ceil(gap)
            actions.append({**base, "kind": "purchase", "qty": qty, "from": "",
                            "text": tr(f"{r} 还缺 {qty:,.0f} 件，需要采购", f"{r} still short {qty:,.0f} pcs: purchase")})
    return actions


STATUS_ORDER = {"purchase": 0, "transfer": 1, "to_retail": 2, "incoming": 3, "ok": 4, "inactive": 5, "missing": 6}


def _capacity(components: list[dict], region_stock: dict[str, dict[str, dict]], region: str, key: str) -> Optional[int]:
    """How many of a listing the region's stock (`key` pool or pools) can make."""
    if not components:
        return None
    best: Optional[int] = None
    for c in components:
        regions = region_stock.get(c["sku"])
        if regions is None:
            return None
        cell = regions[region]
        pcs = sum(cell[k] for k in key.split("+"))
        units = max(1, int(c["units"]))
        n = int(pcs // units)
        best = n if best is None else min(best, n)
    return best


def compute(pull: Optional[dict], products: list[dict], listings: list[dict], s: Settings) -> dict:
    stock = merge_warehouses(pull["stock"]) if pull else {}
    sales: dict[str, dict] = {}
    retail_skus: dict[str, list[str]] = defaultdict(list)
    for r in (pull or {}).get("sales", []):
        agg = sales.setdefault(r["sku"], {"sale_7": 0.0, "sale_30": 0.0, "avg_7": 0.0, "avg_30": 0.0,
                                          "case_rate": r.get("case_rate"), "product_name": r.get("product_name")})
        for k in ("sale_7", "sale_30", "avg_7", "avg_30"):
            agg[k] += r.get(k) or 0
        retail_skus[r["sku"]].append(r["retail_sku"])

    used: dict[str, list[int]] = defaultdict(list)
    alive_used: dict[str, list[int]] = defaultdict(list)
    for l in listings:
        for c in l["components"]:
            used[c["sku"]].append(l["listing_no"])
            if l["alive"]:
                alive_used[c["sku"]].append(l["listing_no"])

    region_stock: dict[str, dict[str, dict]] = {}
    rows = []
    warehouses: set[str] = set()
    for p in products:
        sku = p["sku"]
        whs = stock.get(sku)
        sale = sales.get(sku)
        warehouses.update((whs or {}).keys())
        regions = by_region(whs or {}) if whs is not None else None
        if regions is not None:
            region_stock[sku] = regions
        daily = 0.0
        if sale:
            daily = sale["avg_7"] if s.demand_window == 7 else sale["avg_30"]
        active = bool(alive_used.get(sku)) or not used.get(sku)
        actions: list[dict] = []
        if regions is None:
            status = "missing"
        elif not active:
            status = "inactive"
        else:
            actions = suggest(regions, daily, (sale or {}).get("case_rate"), s)
            status = min((a["kind"] for a in actions), key=STATUS_ORDER.get, default="ok")
        total_retail = sum(r["retail_on_hand"] for r in (regions or {}).values())
        rows.append({
            "sku": sku,
            "name": p["name"] or (sale or {}).get("product_name") or "",
            "brand": p["brand"],
            "batch": p["batch"],
            "retail_skus": retail_skus.get(sku, []),
            "found": regions is not None,
            "warehouses": whs or {},
            "regions": regions,
            "sales": sale,
            "daily": daily,
            "cover_days": (total_retail / daily) if daily > 0 else None,
            "listings": used.get(sku, []),
            "alive_listings": len(alive_used.get(sku, [])),
            "status": status,
            "actions": actions,
        })
    rows.sort(key=lambda r: (STATUS_ORDER[r["status"]], r["batch"] or 99))

    out_listings = []
    for l in listings:
        cap = {}
        for region in REGIONS:
            cap[region] = {
                "retail": _capacity(l["components"], region_stock, region, "retail_on_hand"),
                "with_wholesale": _capacity(l["components"], region_stock, region, "retail_on_hand+wholesale_on_hand"),
            }
        weight_total = None
        if l.get("weight_lb") is not None or l.get("weight_oz") is not None:
            weight_total = (l.get("weight_lb") or 0) + (l.get("weight_oz") or 0) / 16
        out_listings.append({**l, "capacity": cap, "weight_total_lb": weight_total})

    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["status"]] += 1
    return {
        "pull": None if not pull else {k: pull[k] for k in ("id", "pulled_at", "requests", "skus", "found", "warnings")},
        "warehouses": sorted(warehouses, key=lambda w: (region_of(w) or "Z", w)),
        "regions": list(REGIONS),
        "skus": rows,
        "listings": out_listings,
        "counts": dict(counts),
        "settings": s.model_dump(),
    }
