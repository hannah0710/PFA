"""From the stored data to what the pages show.

- **Stock** (my168): per catalog SKU and warehouse. A my168 retail SKU belongs
  to a catalog SKU when it is the SKU or `<SKU>-…` (DBW550GE-A → DBW550GE),
  the longest such SKU winning. Two retail SKUs of one product add their
  retail stock; the wholesale stock they both report is taken once.
- **Sales** (my168 Temu orders, cancelled ones left out): each order line is a
  listing (its `shop_sku` is the Temu SKU ID) and ships `items` — retail SKUs
  and pieces — from the order's warehouse. So demand is known per SKU *per
  warehouse*, and sales per listing.
- **Regions**: warehouses named `NJ…` are NJ, `CA` is CA.

Suggestions, per SKU and region R (the other is O), in pieces:
- demand_R = pieces shipped from R in the last `demand_window` days ÷ days;
- low when retail available + waiting to be received < max(low_days ×
  demand_R, min_retail_pcs);
- the gap up to max(target_days × demand_R, min_retail_pcs) is filled from
  R's wholesale stock (move to e-commerce), then O's spare (O's retail above
  its own target, then O's wholesale: a transfer), and the rest is to buy.
Only SKUs used by a live listing (or by none) get suggestions.
"""

import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management.sheet import image_base
from pfa_tools.tools.temu_management.settings import Settings
from pfa_tools.tools.temu_management.store import STOCK_FIELDS

REGIONS = ("NJ", "CA")
RETAIL = ("retail_available", "wait_receive", "outbounding", "abnormal")
WHOLESALE = ("wholesale_available", "wholesale_locked")
WINDOWS = (7, 30)


def region_of(warehouse: str) -> Optional[str]:
    name = (warehouse or "").strip().upper()
    if name.startswith("NJ"):
        return "NJ"
    if name == "CA" or name.startswith("CA("):
        return "CA"
    return None


class SkuMatcher:
    def __init__(self, skus):
        self.skus = {s.upper() for s in skus}
        self._by_len = sorted(self.skus, key=len, reverse=True)
        self._cache: dict[str, Optional[str]] = {}

    def __call__(self, number: str) -> Optional[str]:
        number = (number or "").strip().upper()
        if number not in self._cache:
            hit = number if number in self.skus else next(
                (s for s in self._by_len if number.startswith(s + "-")), None)
            self._cache[number] = hit
        return self._cache[number]


def _empty() -> dict:
    return {k: 0.0 for k in STOCK_FIELDS}


def stock_images(rows: list[dict], match: SkuMatcher) -> dict[str, str]:
    """{sku: my168 picture}, the fallback when the sheet has none."""
    out: dict[str, str] = {}
    for r in rows:
        sku = match(r["retail_sku"])
        if sku and r.get("image_path") and sku not in out:
            out[sku] = image_base(r["image_path"])
    return out


def merge_stock(rows: list[dict], match: SkuMatcher) -> tuple[dict[str, dict[str, dict]], dict, dict]:
    """({sku: {warehouse: numbers}}, {sku: [retail SKUs]}, {sku: case pack})."""
    out: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(_empty))
    retail: dict[str, set] = defaultdict(set)
    case: dict[str, int] = {}
    for r in rows:
        sku = match(r["retail_sku"])
        if not sku:
            continue
        retail[sku].add(r["retail_sku"])
        if r.get("case_rate"):
            case.setdefault(sku, int(r["case_rate"]))
        cell = out[sku][r["warehouse"]]
        for k in RETAIL:
            cell[k] += r.get(k) or 0
        for k in WHOLESALE:
            cell[k] = max(cell[k], r.get(k) or 0)
    return ({s: dict(w) for s, w in out.items()}, {s: sorted(v) for s, v in retail.items()}, case)


def by_region(warehouses: dict[str, dict]) -> dict[str, dict]:
    regions = {r: _empty() for r in REGIONS}
    for name, cell in warehouses.items():
        region = region_of(name)
        if region:
            for k in STOCK_FIELDS:
                regions[region][k] += cell.get(k, 0)
    return regions


def _cancelled(o: dict) -> bool:
    return (o.get("status") or 0) < 0 or "cancel" in (o.get("status_name") or "").lower()


def _is_temu(o: dict) -> bool:
    return "temu" in (o.get("platform") or "").lower() or "temu" in (o.get("shop") or "").lower()


def sales(orders: list[dict], match: SkuMatcher, now: datetime) -> dict:
    """Pieces per SKU per region and listings sold per Temu SKU ID, over 7 and
    30 days, plus retail SKUs shipped that no catalog SKU matches."""
    cut = {w: (now - timedelta(days=w)).isoformat() for w in WINDOWS}
    pieces: dict[str, dict] = defaultdict(lambda: {w: defaultdict(float) for w in WINDOWS})
    listing: dict[str, dict] = defaultdict(lambda: {w: 0.0 for w in WINDOWS})
    unknown_items: dict[str, float] = defaultdict(float)
    names: dict[str, str] = {}
    counted = 0
    for o in orders:
        if _cancelled(o) or not _is_temu(o) or not o.get("created_at"):
            continue
        region = region_of(o["warehouse"])
        windows = [w for w in WINDOWS if o["created_at"] >= cut[w]]
        if not windows:
            continue
        counted += 1
        for line in o["lines"]:
            names.setdefault(line["shop_sku"], line["shop_name"])
            for w in windows:
                listing[line["shop_sku"]][w] += line["quantity"]
            for it in line["items"]:
                sku = match(it["product_number"])
                if not sku:
                    if 30 in windows:
                        unknown_items[it["product_number"]] += it["quantity"]
                    continue
                for w in windows:
                    pieces[sku][w][region or "?"] += it["quantity"]
    return {"pieces": pieces, "listing": listing, "names": names, "unknown_items": dict(unknown_items),
            "orders": counted}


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


def suggest(regions: dict[str, dict], daily: dict[str, float], case: Optional[int], s: Settings) -> list[dict]:
    actions: list[dict] = []

    def target(r):
        return max(s.target_days * daily.get(r, 0), s.min_retail_pcs)

    spare = {r: {"retail": max(0.0, regions[r]["retail_available"] - target(r)),
                 "wholesale": regions[r]["wholesale_available"]} for r in REGIONS}
    for r in REGIONS:
        o = "CA" if r == "NJ" else "NJ"
        demand = daily.get(r, 0)
        goal = target(r)
        floor = max(s.low_days * demand, s.min_retail_pcs)
        have = regions[r]["retail_available"] + regions[r]["wait_receive"]
        if goal < 1 or have >= floor:
            continue
        gap = goal - have
        base = {"region": r, "cover_days": (have / demand) if demand > 0 else None, "gap": math.ceil(gap)}
        qty = _round_case(gap, case, regions[r]["wholesale_available"], s.whole_cases)
        if qty > 0:
            actions.append({**base, "kind": "to_retail", "qty": qty, "from": r,
                            "text": tr(f"{r} 批发库存转电商 {qty:,.0f} 件", f"Move {qty:,.0f} pcs wholesale → retail in {r}")})
            gap -= qty
        for pool in ("retail", "wholesale"):
            if gap <= 0:
                break
            qty = _round_case(gap, case, spare[o][pool], s.whole_cases)
            if qty > 0:
                spare[o][pool] -= qty
                kind_zh = "电商" if pool == "retail" else "批发"
                actions.append({**base, "kind": "transfer", "qty": qty, "from": o, "pool": pool,
                                "text": tr(f"从 {o} 调拨 {qty:,.0f} 件到 {r}（{o} {kind_zh}库存）",
                                           f"Transfer {qty:,.0f} pcs {o} → {r} (from {o} {pool})")})
                gap -= qty
        if gap > 0:
            qty = math.ceil(gap)
            actions.append({**base, "kind": "purchase", "qty": qty, "from": "",
                            "text": tr(f"{r} 还缺 {qty:,.0f} 件，需要采购", f"{r} still short {qty:,.0f} pcs: purchase")})
    return actions


STATUS_ORDER = {"purchase": 0, "transfer": 1, "to_retail": 2, "ok": 3, "inactive": 4, "missing": 5}


def _capacity(components: list[dict], region_stock: dict, region: str, pools: tuple[str, ...]) -> Optional[int]:
    """How many of a listing the region's stock (the given pools) can make."""
    if not components:
        return None
    best: Optional[int] = None
    for c in components:
        regions = region_stock.get(c["sku"])
        if regions is None:
            return None
        pcs = sum(regions[region][k] for k in pools)
        n = int(pcs // max(1, int(c["units"])))
        best = n if best is None else min(best, n)
    return best


def compute(pull: Optional[dict], products: list[dict], listings: list[dict], orders: list[dict], s: Settings,
            now: Optional[datetime] = None) -> dict:
    now = now or datetime.now().astimezone()
    match = SkuMatcher(p["sku"] for p in products)
    stock, retail_skus, cases = merge_stock(pull["stock"] if pull else [], match)
    fallback = stock_images(pull["stock"] if pull else [], match)
    images = {p["sku"]: p.get("image_url") or fallback.get(p["sku"], "") for p in products}
    sold = sales(orders, match, now)

    used: dict[str, list[int]] = defaultdict(list)
    alive_used: dict[str, list[int]] = defaultdict(list)
    for l in listings:
        if not l["in_sheet"]:
            continue
        for c in l["components"]:
            used[c["sku"]].append(l["id"])
            if l["alive"]:
                alive_used[c["sku"]].append(l["id"])

    region_stock: dict[str, dict] = {}
    rows = []
    warehouses: set[str] = set()
    for p in products:
        sku = p["sku"]
        whs = stock.get(sku)
        pcs = sold["pieces"].get(sku)
        if whs is None and pcs:
            # my168's stock list leaves out products with no stock anywhere;
            # one that sells is out of stock, not unknown.
            whs = {}
        warehouses.update((whs or {}).keys())
        regions = by_region(whs) if whs is not None else None
        if regions is not None:
            region_stock[sku] = regions
        region_sales = {w: {r: (pcs[w].get(r, 0.0) if pcs else 0.0) for r in REGIONS} for w in WINDOWS}
        daily = {r: region_sales[s.demand_window][r] / s.demand_window for r in REGIONS}
        active = bool(alive_used.get(sku)) or not used.get(sku)
        actions: list[dict] = []
        if regions is None:
            status = "missing"
        elif not active:
            status = "inactive"
        else:
            actions = suggest(regions, daily, cases.get(sku), s)
            status = min((a["kind"] for a in actions), key=STATUS_ORDER.get, default="ok")
        cover = {r: ((regions or {}).get(r, {}).get("retail_available", 0) / daily[r]) if daily[r] > 0 else None
                 for r in REGIONS}
        rows.append({
            "sku": sku, "name": p["name"], "brand": p["brand"], "batch": p["batch"], "image": images.get(sku, ""),
            "retail_skus": retail_skus.get(sku, []), "case_rate": cases.get(sku), "found": regions is not None,
            "warehouses": whs or {}, "regions": regions,
            "sales": {str(w): region_sales[w] for w in WINDOWS},
            "daily": daily, "cover_days": cover,
            "listings": used.get(sku, []), "alive_listings": len(alive_used.get(sku, [])),
            "status": status, "actions": actions,
        })
    rows.sort(key=lambda r: (STATUS_ORDER[r["status"]], -(r["sales"]["30"]["NJ"] + r["sales"]["30"]["CA"]),
                             r["batch"] or 99))

    known_ids = {l["temu_sku_id"] for l in listings if l["temu_sku_id"]}
    out_listings = []
    for l in listings:
        cap = {r: {"retail": _capacity(l["components"], region_stock, r, ("retail_available",)),
                   "with_wholesale": _capacity(l["components"], region_stock, r,
                                               ("retail_available", "wholesale_available"))} for r in REGIONS}
        weight = None
        if l.get("weight_lb") is not None or l.get("weight_oz") is not None:
            weight = (l.get("weight_lb") or 0) + (l.get("weight_oz") or 0) / 16
        got = sold["listing"].get(l["temu_sku_id"]) if l["temu_sku_id"] else None
        pics = [images[c["sku"]] for c in l["components"] if images.get(c["sku"])]
        out_listings.append({**l, "capacity": cap, "weight_total_lb": weight,
                             "images": list(dict.fromkeys(pics)),
                             "sold": {str(w): (got[w] if got else 0.0) for w in WINDOWS}})
    unknown_listings = sorted(({"temu_sku_id": k, "name": sold["names"].get(k, ""), "sold_30": v[30]} for k, v in sold["listing"].items()
                               if k not in known_ids and v[30] > 0), key=lambda x: -x["sold_30"])

    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["status"]] += 1
    return {
        "pull": None if not pull else {k: pull[k] for k in ("id", "pulled_at", "requests", "stock_rows", "orders", "warnings")},
        "warehouses": sorted(warehouses, key=lambda w: (region_of(w) or "Z", w)),
        "regions": list(REGIONS),
        "skus": rows,
        "images": {k: v for k, v in images.items() if v},
        "listings": out_listings,
        "counts": dict(counts),
        "orders_counted": sold["orders"],
        "unknown_listings": unknown_listings,
        "unknown_items": sold["unknown_items"],
        "settings": s.model_dump(),
    }
