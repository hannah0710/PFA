"""Realized markup by category × origin, from a pull.py run → xlsx + summary.json.

    ./run.sh analyze.py <run dir> [--policy policy.json]

Lines kept: real outside wholesale — status Confirmed / Abnormal / Preparing /
Completed; trade type not Transfer / LockStock; customer not DC Temu and not
one of our own companies; price and cost both > 0. Clearance SKUs (the
low-turnover list) and outliers (markup < -50% or > 300%) are kept out of the
main figures and listed on their own.

Per piece, as OrderDetails gives it: revenue = discountedPrice × quantityTotal
less the order's header discounts pro rata; cost = costPrice × quantityTotal
(the landed cost recorded on the order). Markup = revenue / cost − 1,
GPR = 1 − cost / revenue.

Customers are split in two reference lines for pfa.com's posted prices:
大客户 (the top accounts by revenue, and chain / key-account categories) = the
lowest prices we give, the competitive edge; 中小客户 (everyone else outside —
retail, wholesale, jobbers, online sellers …) = what small buyers already pay,
the margin edge.

--policy policy.json prices last year's lines as pfa.com would (see simulate).
"""

import argparse
import csv
import json
import math
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import openpyxl
from pull import load_details
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
LOW_TURNOVER = REPO / "low-turnover-tracker" / "backend" / "data" / "source.xlsx"
#: Until the run's own master is pulled: restock's slim copy from the same day.
FALLBACK_PRODUCTS = Path.home() / ".pfa-tools" / "restock" / "2026-10-16" / "raw" / "products.json"
PRICES_DB = REPO / "price-watch" / "data" / "prices.db"
#: Brands whose prices retailers can easily compare (one per line, lower case).
NATIONAL_BRANDS_FILE = HERE / "national_brands.txt"

WINDOW = ("2025-10-16", "2026-10-16")  # [begin, end)
YOY_THIS = ("2026-01-01", "2026-10-01")
YOY_LAST = ("2025-01-01", "2025-10-01")

KEEP_STATUSES = {16, 17, 20, 40}
NOT_SALES = {2, 3}
DC_TEMU = "889ce4bd-f3d9-4aa1-98e0-9db5fe7518bb"
#: Our own companies as customers — inter-company moves, not market prices.
OWN = re.compile(r"\b(MY\s*SALES|MY\s*TRADING|UNITED\s*SCENTS|PFA\b|PFA\s*TECH)", re.I)

#: 百货 is the wide sense: every known category that isn't perfume, 日化 or food
#: (toys, seasonal, electronics, kitchen, school & office, disposables …).
PERFUME = {"Perfume"}
CHEMICAL = {"Cleaning", "Personal Care", "Laundry", "Oral Care", "Candle & Air Freshen", "Cosmetics", "Medical"}
FOOD = {"Food"}
UNITS = ["进口香水", "进口百货", "进口日化", "本土日化", "本土香水", "本土百货"]
MAIN_UNITS = UNITS[:4]
LOCAL = {"USA", "United States", "US", "America"}

OUTLIER = (-0.5, 3.0)
KEY_ACCOUNTS = 10
#: Customer categories (biz.pfa.com customer.categoryName) that are chains /
#: key accounts; with the top accounts by revenue they form 大客户.
KEY_CATEGORIES = {"Chain Store", "National Chain", "Important"}
OTHER_CATEGORIES = {"Employee"}
TIERS = ["大客户", "中小客户"]
#: Order sizes on a small customer's scale — what pfa.com's volume tiers act on.
SIZE_BANDS = [(0, 500, "<$500"), (500, 2000, "$500–2k"), (2000, 5000, "$2k–5k"), (5000, 10000, "$5k–10k"),
              (10000, math.inf, "≥$10k")]
MARKUP_BANDS = [(-math.inf, 0.15, "<15%"), (0.15, 0.25, "15–25%"), (0.25, 0.35, "25–35%"),
                (0.35, 0.50, "35–50%"), (0.50, math.inf, "≥50%")]


# --- load ---------------------------------------------------------------------------


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def clearance_skus() -> set[str]:
    if not LOW_TURNOVER.exists():
        return set()
    wb = openpyxl.load_workbook(LOW_TURNOVER, read_only=True)
    skus = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[1] not in (None, ""):
                skus.add(str(row[1]).strip())
    return skus


def msrp_by_sku() -> dict[str, float]:
    if not PRICES_DB.exists():
        return {}
    con = sqlite3.connect(PRICES_DB)
    rows = con.execute(
        "select sku, max(suggest_retail_price) from prices "
        "where run_id = (select max(run_id) from runs) and suggest_retail_price > 0 group by sku"
    ).fetchall()
    return {str(s): float(p) for s, p in rows}


def national_brands() -> set[str]:
    if not NATIONAL_BRANDS_FILE.exists():
        return set()
    lines = NATIONAL_BRANDS_FILE.read_text(encoding="utf-8").splitlines()
    return {l.strip().lower() for l in lines if l.strip() and not l.startswith("#")}


def group_of(category: str) -> str:
    if category in PERFUME:
        return "香水"
    if category in CHEMICAL:
        return "日化"
    if category in FOOD:
        return "食品"
    return "百货" if category else "其他"


def origin_of(name: str) -> str:
    if not name:
        return "未知"
    return "本土" if name.strip() in LOCAL else "进口"


def day(s: str) -> str:
    return (s or "")[:10]


def lines_from(run: Path) -> tuple[list[dict], list[dict], dict]:
    raw = run / "raw"
    orders = load_json(raw / "orders.json")["orders"]
    details = load_details(raw)
    products = load_json(raw / "products.json") if (raw / "products.json").exists() else load_json(FALLBACK_PRODUCTS)
    # Other companies' and disabled products (pull.py --products-extra) fill in
    # what the login company's master lacks; the master wins where both have it.
    extra = load_json(raw / "products_extra.json")["products"] if (raw / "products_extra.json").exists() else []
    by_id = {p["id"]: p for p in extra + products if p.get("id")}
    by_sku = {str(p.get("number")): p for p in extra + products if p.get("number")}
    clearance = clearance_skus()
    msrp = msrp_by_sku()
    national = national_brands()

    # originCode → name, learnt from lines whose product the master knows.
    code_names: dict[str, Counter] = defaultdict(Counter)
    for d in details.values():
        for s in (d.get("order") or {}).get("subs") or []:
            p = by_id.get(s.get("productId")) or by_sku.get(str(s.get("number")))
            if p and p.get("originName") and s.get("originCode"):
                code_names[s["originCode"]][p["originName"]] += 1
    code_name = {c: n.most_common(1)[0][0] for c, n in code_names.items()}

    kept: list[dict] = []
    dropped: list[dict] = []
    stats = Counter()
    for oid, d in details.items():
        o = d.get("order") or {}
        head = orders.get(oid) or {}
        cust = o.get("customerName") or head.get("customerName") or ""
        why = None
        if o.get("status") not in KEEP_STATUSES:
            why = f"状态 {o.get('statusName')}"
        elif o.get("tradeType") in NOT_SALES:
            why = f"贸易类型 {o.get('tradeTypeName')}"
        elif o.get("customerId") == DC_TEMU:
            why = "DC Temu"
        elif OWN.search(cust):
            why = "公司间往来"
        elif (o.get("currencyUnitCode") or "$") != "$":
            why = f"币种 {o.get('currencyUnitCode')}"
        subs = o.get("subs") or []
        if why:
            stats[why] += 1
            dropped.append({"order": o.get("number"), "customer": cust, "date": day(o.get("orderTime")), "reason": why,
                            "amount": o.get("amount")})
            continue
        stats["保留订单"] += 1
        gross = sum(float(s.get("totalDiscountedPrice") or 0) for s in subs)
        off = float(o.get("discountAmount") or 0) + float(o.get("promptPaymentDiscountAmount") or 0)
        factor = (1 - off / gross) if gross > 0 and off > 0 else 1.0
        for s in subs:
            qty = float(s.get("quantityTotal") or 0) - float(s.get("quantityReturn") or 0) * float(s.get("rate") or 1)
            price = float(s.get("discountedPrice") or s.get("price") or 0) * factor
            cost = float(s.get("costPrice") or 0)
            sku = str(s.get("number") or "")
            p = by_id.get(s.get("productId")) or by_sku.get(sku) or {}
            category = p.get("categoryEnglishName") or ""
            origin_name = p.get("originName") or code_name.get(s.get("originCode") or "", "")
            g, og = group_of(category), origin_of(origin_name)
            line = {
                "order": o.get("number"), "orderId": oid, "corp": o.get("corpName") or head.get("corpName"),
                "warehouse": o.get("warehouseName"), "date": day(o.get("orderTime")),
                "month": day(o.get("orderTime"))[:7], "status": o.get("statusName"),
                "tradeType": o.get("tradeTypeName"), "customer": cust, "customerCode": o.get("customerCode"),
                "orderAmount": float(o.get("amount") or 0),
                "custCategory": ((o.get("customer") or {}).get("categoryName") or "").strip() or "（未分类）",
                "source": o.get("source", head.get("source")),
                "term": o.get("termTypeName") or head.get("termTypeName") or "",
                "sku": sku, "name": s.get("englishName") or s.get("name"), "brand": s.get("brandName"),
                "category": category or "（主数据无）", "origin": origin_name or "（无）",
                "group": g, "originGroup": og, "unit": f"{og}{g}" if og != "未知" and g in ("香水", "百货", "日化") else "",
                "qty": qty, "price": price, "listPrice": float(s.get("salePrice") or 0),
                "minPrice": float(s.get("minPrice") or 0), "cost": cost,
                "erpGpr": (float(s["grossProfitRate"]) / 100) if s.get("grossProfitRate") is not None else None,
                "lastBook": float((s.get("lastBook") or {}).get("price") or 0),
                "msrp": msrp.get(sku, 0.0), "matched": bool(p), "clearance": sku in clearance,
                "national": (s.get("brandName") or "").strip().lower() in national,
            }
            if qty <= 0:
                stats["行：数量为 0（全退）"] += 1
                continue
            if price <= 0 or cost <= 0:
                stats["行：单价或成本为 0"] += 1
                line["flag"] = "单价或成本为 0"
                dropped.append({**line, "reason": "单价或成本为 0"})
                continue
            line["revenue"] = price * qty
            line["costTotal"] = cost * qty
            line["markup"] = price / cost - 1
            line["gpr"] = 1 - cost / price
            line["flag"] = ("清仓" if line["clearance"] else
                            "极端值" if not OUTLIER[0] <= line["markup"] <= OUTLIER[1] else "")
            kept.append(line)
    return kept, dropped, dict(stats)


# --- stats --------------------------------------------------------------------------


def wquantile(pairs: list[tuple[float, float]], q: float) -> float:
    """Weighted quantile of (value, weight)."""
    pairs = sorted(p for p in pairs if p[1] > 0)
    if not pairs:
        return float("nan")
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total:
            return v
    return pairs[-1][0]


def summarize(lines: list[dict]) -> dict:
    rev = sum(l["revenue"] for l in lines)
    cost = sum(l["costTotal"] for l in lines)
    pairs = [(l["markup"], l["revenue"]) for l in lines]
    listed = [l for l in lines if l["listPrice"] > 0]
    list_cost = sum(l["cost"] * l["qty"] for l in listed)
    list_rev = sum(l["listPrice"] * l["qty"] for l in listed)
    with_msrp = [l for l in lines if l["msrp"] > 0]
    below_min = [l for l in lines if l["minPrice"] > 0 and l["price"] < l["minPrice"] - 1e-6]
    return {
        "orders": len({l["orderId"] for l in lines}), "lines": len(lines),
        "skus": len({l["sku"] for l in lines}), "customers": len({l["customer"] for l in lines}),
        "revenue": rev, "cost": cost, "gp": rev - cost,
        "markup": rev / cost - 1 if cost else float("nan"),
        "gpr": 1 - cost / rev if rev else float("nan"),
        "p10": wquantile(pairs, 0.10), "p25": wquantile(pairs, 0.25), "p50": wquantile(pairs, 0.50),
        "p75": wquantile(pairs, 0.75), "p90": wquantile(pairs, 0.90),
        "listMarkup": list_rev / list_cost - 1 if list_cost else float("nan"),
        "offList": 1 - sum(l["revenue"] for l in listed) / list_rev if list_rev else float("nan"),
        "belowMinShare": sum(l["revenue"] for l in below_min) / rev if rev else float("nan"),
        "retailerMargin": wquantile([(1 - l["price"] / l["msrp"], l["revenue"]) for l in with_msrp], 0.5)
        if with_msrp else float("nan"),
        "msrpCoverage": sum(l["revenue"] for l in with_msrp) / rev if rev else float("nan"),
    }


def in_range(lines, rng):
    return [l for l in lines if rng[0] <= l["date"] < rng[1]]


def by(lines, key):
    out = defaultdict(list)
    for l in lines:
        out[key(l)].append(l)
    return out


def elasticity(lines: list[dict]) -> dict:
    """Pooled slope of log(qty) on log(price / SKU median price), per SKU with
    at least 3 lines at 2+ price points. A rough sign of price sensitivity."""
    xs, ys = [], []
    for sku_lines in by(lines, lambda l: l["sku"]).values():
        prices = {round(l["price"], 3) for l in sku_lines}
        if len(sku_lines) < 3 or len(prices) < 2:
            continue
        med = statistics.median(l["price"] for l in sku_lines)
        mq = statistics.median(l["qty"] for l in sku_lines)
        for l in sku_lines:
            xs.append(math.log(l["price"] / med))
            ys.append(math.log(l["qty"] / mq))
    if len(xs) < 30:
        return {"n": len(xs), "slope": float("nan")}
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else float("nan")
    return {"n": len(xs), "slope": slope}


def repeat_by_band(lines: list[dict], window_end: str) -> list[dict]:
    """(customer, SKU) pairs first bought in the window's first 9 months: share
    bought again in the window, by the markup of the first purchase."""
    cutoff = f"{int(window_end[:4]) - 1}{window_end[4:]}"  # window start
    first_end = _add_months(cutoff, 9)
    pairs = by(lines, lambda l: (l["customer"], l["sku"]))
    rows = defaultdict(lambda: [0, 0])
    for ls in pairs.values():
        ls = sorted(ls, key=lambda l: l["date"])
        if ls[0]["date"] >= first_end:
            continue
        band = band_of(ls[0]["markup"])
        rows[band][0] += 1
        rows[band][1] += any(l["date"] > ls[0]["date"] and l["orderId"] != ls[0]["orderId"] for l in ls[1:])
    return [{"band": b, "pairs": rows[b][0], "repeat": rows[b][1] / rows[b][0] if rows[b][0] else float("nan")}
            for _, _, b in MARKUP_BANDS if b in rows]


def _add_months(d: str, n: int) -> str:
    y, m = int(d[:4]), int(d[5:7]) + n
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}{d[7:]}"


def band_of(m: float) -> str:
    for lo, hi, name in MARKUP_BANDS:
        if lo <= m < hi:
            return name
    return MARKUP_BANDS[-1][2]


def pay_kind(term: str) -> str:
    """现结 (COD / prepaid — what pfa.com is), 账期 (NETn), or 其他 (check, card …)."""
    t = (term or "").upper()
    if "NET" in t:
        return "账期"
    if "COD" in t or "PREPA" in t:
        return "现结"
    return "其他"


def tier_discount(tiers: list, amount: float) -> float:
    """The volume discount an order of `amount` gets: tiers = [[min amount, discount], …]."""
    d = 0.0
    for lo, off in sorted(tiers):
        if amount >= lo:
            d = off
    return d


def pfa_price(l: dict, p: dict, msrp_margin: float, amount: float) -> tuple[float, str]:
    """pfa.com's price for a line: cost × (1 + base) less the order's volume
    discount, capped so a retailer keeps msrp_margin off MSRP. Never below
    cost × (1 + floor): a cap that would go under it is reported, not applied.
    A unit's `nationalBrand` rule, when set, prices its national-brand lines
    (fields it leaves out come from the unit's own rule)."""
    if l.get("national") and p.get("nationalBrand"):
        p = {**p, **p["nationalBrand"]}
    price = l["cost"] * (1 + p["base"]) * (1 - tier_discount(p.get("tiers") or [], amount))
    note = ""
    if l["msrp"] > 0 and msrp_margin:
        cap = l["msrp"] * (1 - msrp_margin)
        if cap < price:
            floor_price = l["cost"] * (1 + p["floor"])
            if cap >= floor_price:
                price, note = cap, "MSRP 封顶"
            else:
                price, note = floor_price, "MSRP 与底线冲突"
    return price, note


def simulate(lines: list[dict], policy: dict, order_amt: dict) -> dict:
    """Last year's lines priced as pfa.com would, quantities unchanged, vs what
    each customer actually paid — per unit × tier, and per unit × order size
    for 中小客户. `higher` = pfa.com dearer than what they paid (a reason to
    buy elsewhere), `lower` = cheaper (margin given away)."""
    msrp_margin = policy.get("msrpMargin", 0)
    units = {k: v for k, v in policy.items() if k in MAIN_UNITS}

    def run(ls, unit, p):
        rev = sum(l["revenue"] for l in ls)
        cost = sum(l["costTotal"] for l in ls)
        new_rev, hi5, lo5, notes, ratios = 0.0, 0.0, 0.0, Counter(), []
        for l in ls:
            np_, note = pfa_price(l, p, msrp_margin, order_amt[l["orderId"]])
            new_rev += np_ * l["qty"]
            r = np_ / l["price"] - 1
            ratios.append((r, l["revenue"]))
            hi5 += l["revenue"] if r > 0.05 else 0
            lo5 += l["revenue"] if r < -0.05 else 0
            if note:
                notes[note] += 1
        return {"unit": unit, "lines": len(ls), "revenue": rev, "newRevenue": new_rev,
                "gp": rev - cost, "newGp": new_rev - cost, "gpDelta": new_rev - rev,
                "markup": rev / cost - 1 if cost else float("nan"),
                "newMarkup": new_rev / cost - 1 if cost else float("nan"),
                "priceVsPaidP50": wquantile(ratios, 0.5), "higherOver5": hi5 / rev if rev else 0,
                "lowerOver5": lo5 / rev if rev else 0, "msrpCapped": notes["MSRP 封顶"],
                "msrpConflict": notes["MSRP 与底线冲突"]}

    out = {"byTier": [], "byBrand": [], "bySize": [], "conflicts": []}
    for unit, p in units.items():
        ls = [l for l in lines if l["unit"] == unit]
        for tier in TIERS:
            tl = [l for l in ls if l["tier"] == tier]
            if tl:
                out["byTier"].append({"tier": tier, **run(tl, unit, p)})
                if p.get("nationalBrand"):
                    for name, nat in (("国际品牌", True), ("自有及无品牌", False)):
                        bl = [l for l in tl if l["national"] == nat]
                        if bl:
                            rule = {**p, **p["nationalBrand"]} if nat else p
                            out["byBrand"].append({"tier": tier, "brand": name, "base": rule["base"], **run(bl, unit, p)})
        sme = [l for l in ls if l["tier"] == "中小客户"]
        for lo, hi, name in SIZE_BANDS:
            tl = [l for l in sme if lo <= order_amt[l["orderId"]] < hi]
            if tl:
                out["bySize"].append({"band": name, "discount": tier_discount(p.get("tiers") or [], lo),
                                      **run(tl, unit, p)})
        seen = set()
        for l in sme:
            _, note = pfa_price(l, p, msrp_margin, order_amt[l["orderId"]])
            if note == "MSRP 与底线冲突" and l["sku"] not in seen:
                seen.add(l["sku"])
                rule = {**p, **p["nationalBrand"]} if l["national"] and p.get("nationalBrand") else p
                out["conflicts"].append({"unit": unit, "sku": l["sku"], "name": l["name"], "cost": l["cost"],
                                         "msrp": l["msrp"], "floorPrice": l["cost"] * (1 + rule["floor"]),
                                         "msrpCap": l["msrp"] * (1 - msrp_margin)})
    return out


def paired(lines: list[dict]) -> dict:
    """SKUs both tiers bought: what 中小客户 paid vs 大客户 for the same SKU,
    weighted by 中小客户 revenue — the tier gap without the product mix."""
    a = defaultdict(lambda: {"大客户": [0.0, 0.0, 0.0], "中小客户": [0.0, 0.0, 0.0]})
    for l in lines:
        if l["tier"] in TIERS:
            t = a[l["sku"]][l["tier"]]
            t[0] += l["revenue"]; t[1] += l["qty"]; t[2] += l["costTotal"]
    gaps, ka_rev, ka_cost, sme_rev, sme_cost, n = [], 0.0, 0.0, 0.0, 0.0, 0
    for sku, t in a.items():
        k, m = t["大客户"], t["中小客户"]
        if k[1] <= 0 or m[1] <= 0:
            continue
        n += 1
        gaps.append(((m[0] / m[1]) / (k[0] / k[1]) - 1, m[0]))
        ka_rev += k[0]; ka_cost += k[2]; sme_rev += m[0]; sme_cost += m[2]
    return {"pairedSkus": n, "smeRevenue": sme_rev, "kaMarkup": ka_rev / ka_cost - 1 if ka_cost else float("nan"),
            "smeMarkup": sme_rev / sme_cost - 1 if sme_cost else float("nan"),
            "gapP25": wquantile(gaps, 0.25), "gapP50": wquantile(gaps, 0.5), "gapP75": wquantile(gaps, 0.75)}


# --- xlsx ---------------------------------------------------------------------------

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="44546A")
PCT = {"markup", "gpr", "p10", "p25", "p50", "p75", "p90", "listMarkup", "offList", "belowMinShare",
       "retailerMargin", "msrpCoverage", "share", "repeat", "increasePct", "target", "floor", "ceiling",
       "erpGpr", "delta", "markup2025", "gpr2025", "markup2026", "gpr2026", "vsLastBookP50",
       "newMarkup", "priceVsPaidP50", "higherOver5", "lowerOver5", "gapP25", "gapP50", "gapP75", "kaMarkup",
       "smeMarkup", "retailerMarginUnder40", "discount", "base"}
MONEY = {"revenue", "cost", "gp", "newRevenue", "newGp", "gpDelta", "increase", "amount", "costTotal",
         "orderAmount", "rev2025", "rev2026", "smeRevenue"}

LABELS = {
    "unit": "分析单元", "orders": "订单数", "lines": "行数", "skus": "SKU 数", "customers": "客户数",
    "revenue": "销售额", "cost": "成本", "gp": "毛利额", "markup": "加权加价率", "gpr": "毛利率",
    "p10": "加价率 P10", "p25": "P25", "p50": "P50（中位）", "p75": "P75", "p90": "P90",
    "listMarkup": "标价加价率", "offList": "成交价低于标价", "belowMinShare": "低于最低价的销售额占比",
    "retailerMargin": "零售商毛利空间（中位）", "msrpCoverage": "有 MSRP 的销售额占比", "share": "销售额占比",
}


def sheet(wb, title: str, rows: list[dict], cols: list[str] = None):
    ws = wb.create_sheet(title)
    if not rows:
        ws.append(["（无数据）"])
        return ws
    cols = cols or list(rows[0].keys())
    ws.append([LABELS.get(c, c) for c in cols])
    for c in ws[1]:
        c.font, c.fill, c.alignment = HEAD, FILL, Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append([_cell(r.get(c)) for c in cols])
    for i, c in enumerate(cols, start=1):
        fmt = "0.0%" if c in PCT else "#,##0" if c in MONEY else None
        if fmt:
            for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                cell.number_format = fmt
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(40, len(LABELS.get(c, c)) * 2 + 2))
    ws.freeze_panes = "B2"
    return ws


def _cell(v):
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v


# --- main ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--policy", type=Path)
    ap.add_argument("--out", type=Path, default=HERE / "out")
    args = ap.parse_args()

    lines, dropped, stats = lines_from(args.run)
    clean = [l for l in lines if not l["flag"]]
    win = in_range(clean, WINDOW)
    win_all = in_range(lines, WINDOW)
    total_rev = sum(l["revenue"] for l in win)

    # tiers: top accounts by window revenue + chain categories = 大客户
    cust_rev = Counter()
    for l in win:
        cust_rev[l["customer"]] += l["revenue"]
    key = {c for c, _ in cust_rev.most_common(KEY_ACCOUNTS)}
    for l in lines + dropped:
        cat = l.get("custCategory", "")
        l["tier"] = ("大客户" if l.get("customer") in key or cat in KEY_CATEGORIES else
                     "其他" if cat in OTHER_CATEGORIES else "中小客户")
    order_amt = _order_amounts(win)

    units = by(win, lambda l: l["unit"] or f"未归类：{l['originGroup']}{l['group']}")
    unit_rows = []
    for u in UNITS + sorted(k for k in units if k not in UNITS):
        if u in units:
            s = summarize(units[u])
            unit_rows.append({"unit": u, "share": s["revenue"] / total_rev, **s,
                              "elasticity": elasticity(units[u])["slope"]})
    unit_rows.append({"unit": "合计", "share": 1.0, **summarize(win), "elasticity": elasticity(win)["slope"]})

    # by group only and origin only, for context
    group_rows = [{"unit": g, **summarize(ls)} for g, ls in sorted(by(win, lambda l: l["group"]).items())]
    origin_rows = [{"unit": o, **summarize(ls)} for o, ls in sorted(by(win, lambda l: l["originGroup"]).items())]

    # months
    month_rows = []
    for m, ls in sorted(by(in_range(clean, ("2025-01-01", WINDOW[1])), lambda l: l["month"]).items()):
        row = {"month": m}
        for u in MAIN_UNITS:
            s = summarize([l for l in ls if l["unit"] == u]) if any(l["unit"] == u for l in ls) else None
            row[f"{u} 销售额"] = s["revenue"] if s else None
            row[f"{u} 加价率"] = s["markup"] if s else None
        month_rows.append(row)

    # tiers: who is in each, then the two reference lines per unit
    tier_rows = []
    for (tier, cat), ls in sorted(by(win, lambda l: (l["tier"], l["custCategory"])).items(),
                                  key=lambda kv: (kv[0][0], -sum(l["revenue"] for l in kv[1]))):
        tier_rows.append({"tier": tier, "custCategory": cat, "customers": len({l["customer"] for l in ls}),
                          "orders": len({l["orderId"] for l in ls}), "revenue": sum(l["revenue"] for l in ls),
                          "share": sum(l["revenue"] for l in ls) / total_rev})
    cust_rows, pair_rows, size_rows, source_rows = [], [], [], []
    for u in MAIN_UNITS + ["合计"]:
        ls = win if u == "合计" else [l for l in win if l["unit"] == u]
        for tier in TIERS + ["其他"]:
            tl = [l for l in ls if l["tier"] == tier]
            if tl:
                cust_rows.append({"unit": u, "tier": tier, **summarize(tl)})
        pair_rows.append({"unit": u, **paired(ls)})
        sme = [l for l in ls if l["tier"] == "中小客户"]
        for lo, hi, name in SIZE_BANDS:
            tl = [l for l in sme if lo <= order_amt[l["orderId"]] < hi]
            if tl:
                size_rows.append({"unit": u, "band": name, **summarize(tl)})
        for src, tl in sorted(by(sme, lambda l: "销售后台（0）" if not l["source"] else f"source {l['source']}").items()):
            source_rows.append({"unit": u, "source": src, **summarize(tl)})
    # payment terms: pfa.com is prepaid; the reps' channel mostly gives credit
    term_rows = []
    for u in MAIN_UNITS + ["合计"]:
        sme = [l for l in win if l["tier"] == "中小客户" and (u == "合计" or l["unit"] == u)]
        for k, tl in sorted(by(sme, lambda l: pay_kind(l["term"])).items()):
            term_rows.append({"unit": u, "payKind": k, **summarize(tl)})
        gaps = defaultdict(lambda: {"账期": [0.0, 0.0], "现结": [0.0, 0.0]})
        for l in sme:
            k = pay_kind(l["term"])
            if k in ("账期", "现结"):
                gaps[l["sku"]][k][0] += l["revenue"]
                gaps[l["sku"]][k][1] += l["qty"]
        g = [((v["账期"][0] / v["账期"][1]) / (v["现结"][0] / v["现结"][1]) - 1, v["账期"][0])
             for v in gaps.values() if v["账期"][1] > 0 and v["现结"][1] > 0]
        term_rows.append({"unit": u, "payKind": "同 SKU：账期价 ÷ 现结价 − 1", "pairedSkus": len(g),
                          "gapP25": wquantile(g, 0.25), "gapP50": wquantile(g, 0.5), "gapP75": wquantile(g, 0.75)})
    top_cust = [{"customer": c, "tier": "大客户" if c in key else "", "revenue": r, "share": r / total_rev,
                 **{f"{u}": summarize([l for l in win if l["customer"] == c and l["unit"] == u])["markup"]
                    if any(l["customer"] == c and l["unit"] == u for l in win) else None for u in MAIN_UNITS}}
                for c, r in cust_rev.most_common(30)]

    # competitiveness proxies — on 中小客户, the buyers pfa.com is for
    comp_rows, repeat_rows = [], []
    for u in MAIN_UNITS:
        for tier in TIERS:
            ls = [l for l in win if l["unit"] == u and l["tier"] == tier]
            if not ls:
                continue
            s = summarize(ls)
            el = elasticity(ls)
            under40 = [l for l in ls if l["msrp"] > 0 and 1 - l["price"] / l["msrp"] < 0.40]
            comp_rows.append({"unit": u, "tier": tier, "retailerMargin": s["retailerMargin"],
                              "msrpCoverage": s["msrpCoverage"],
                              "retailerMarginUnder40": sum(l["revenue"] for l in under40) / s["revenue"],
                              "listMarkup": s["listMarkup"], "offList": s["offList"],
                              "belowMinShare": s["belowMinShare"], "elasticity": el["slope"], "elasticityN": el["n"]})
            for r in repeat_by_band(ls, WINDOW[1]):
                repeat_rows.append({"unit": u, "tier": tier, **r})

    # 进口日化 by brand type: national brands price like 本土日化, own brands don't
    brand_rows, brand_repeat, brand_sizes = [], [], []
    for nat, name in ((True, "国际品牌"), (False, "自有及无品牌")):
        bl = [l for l in win if l["unit"] == "进口日化" and l["national"] == nat]
        for tier in TIERS:
            tl = [l for l in bl if l["tier"] == tier]
            if tl:
                brand_rows.append({"unit": "进口日化", "brand": name, "tier": tier, **summarize(tl)})
        for r in repeat_by_band([l for l in bl if l["tier"] == "中小客户"], WINDOW[1]):
            brand_repeat.append({"unit": "进口日化", "brand": name, **r})
        for lo, hi, band in SIZE_BANDS:
            tl = [l for l in bl if l["tier"] == "中小客户" and lo <= order_amt[l["orderId"]] < hi]
            if tl:
                brand_sizes.append({"unit": "进口日化", "brand": name, "band": band, **summarize(tl)})

    # months, 中小客户 only
    sme_month_rows = []
    for m, ls in sorted(by([l for l in in_range(clean, ("2025-01-01", WINDOW[1])) if l["tier"] == "中小客户"],
                           lambda l: l["month"]).items()):
        row = {"month": m}
        for u in MAIN_UNITS:
            ul = [l for l in ls if l["unit"] == u]
            row[f"{u} 加价率"] = summarize(ul)["markup"] if ul else None
        sme_month_rows.append(row)

    # yoy
    yoy_rows = []
    for u, tier in [(u, t) for u in MAIN_UNITS + ["合计"] for t in ("全部", "中小客户")]:
        keep = lambda l: (u == "合计" or l["unit"] == u) and (tier == "全部" or l["tier"] == tier)
        a = [l for l in in_range(clean, YOY_LAST) if keep(l)]
        b = [l for l in in_range(clean, YOY_THIS) if keep(l)]
        sa, sb = (summarize(a) if a else None), (summarize(b) if b else None)
        yoy_rows.append({"unit": u, "tier": tier, "rev2025": sa and sa["revenue"], "markup2025": sa and sa["markup"],
                         "gpr2025": sa and sa["gpr"], "rev2026": sb and sb["revenue"],
                         "markup2026": sb and sb["markup"], "gpr2026": sb and sb["gpr"],
                         "delta": (sb["gpr"] - sa["gpr"]) if sa and sb else None})

    # mapping and checks
    cat_rows = []
    for (cat, origin), ls in sorted(by(win_all, lambda l: (l["category"], l["origin"])).items(),
                                    key=lambda kv: -sum(l["revenue"] for l in kv[1])):
        cat_rows.append({"category": cat, "origin": origin, "group": ls[0]["group"],
                         "originGroup": ls[0]["originGroup"], "unit": ls[0]["unit"] or "（不参与）",
                         "revenue": sum(l["revenue"] for l in ls), "skus": len({l["sku"] for l in ls})})
    erp = [l for l in win if l["erpGpr"] is not None]
    erp_off = [l for l in erp if abs(l["gpr"] - l["erpGpr"]) > 0.005]
    flagged = [l for l in win_all if l["flag"]]
    cost_drift = _cost_drift(clean)

    summary = {
        "window": WINDOW, "stats": stats, "units": unit_rows, "groups": group_rows, "origins": origin_rows,
        "tiers": tier_rows, "customers": cust_rows, "paired": pair_rows, "sizes": size_rows,
        "sources": source_rows, "terms": term_rows, "brands": brand_rows, "brandRepeat": brand_repeat, "brandSizes": brand_sizes, "topCustomers": top_cust, "competition": comp_rows,
        "repeat": repeat_rows, "yoy": yoy_rows, "months": month_rows, "smeMonths": sme_month_rows,
        "checks": {
            "linesInWindow": len(win_all), "matchedShare": sum(l["matched"] for l in win_all) / max(1, len(win_all)),
            "erpChecked": len(erp), "erpOffOver0.5pt": len(erp_off),
            "clearanceRevenue": sum(l["revenue"] for l in win_all if l["flag"] == "清仓"),
            "outlierRevenue": sum(l["revenue"] for l in win_all if l["flag"] == "极端值"),
            "unclassifiedRevenue": sum(l["revenue"] for l in win if not l["unit"]),
            "costDrift": cost_drift,
            "keyAccounts": sorted(key),
            "orderDateRange": [min(l["date"] for l in lines), max(l["date"] for l in lines)] if lines else None,
        },
    }

    policy = load_json(args.policy) if args.policy else None
    if policy:
        summary["policy"] = policy
        summary["simulation"] = simulate(win, policy, order_amt)
        summary["simulation"]["byPayment"] = [
            {"payKind": k, **r} for k in ("现结", "账期")
            for r in simulate([l for l in win if pay_kind(l["term"]) == k], policy, order_amt)["byTier"]
            if r["tier"] == "中小客户"]
        summary["simulation"]["byBrandSize"] = [
            {"brand": name, **r} for nat, name in ((True, "国际品牌"), (False, "自有及无品牌"))
            for r in simulate([l for l in win if l["national"] == nat and l["tier"] == "中小客户"
                               and l["unit"] == "进口日化"], policy, order_amt)["bySize"]
            if r["unit"] == "进口日化"]

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")

    wb = openpyxl.Workbook()
    readme = wb.active
    readme.title = "说明"
    for row in [
        ["分品类加价率分析", ""], ["数据", str(args.run)], ["主窗口", f"{WINDOW[0]} 至 {WINDOW[1]}（不含）"],
        ["口径", "售价 = discountedPrice（扣表头折扣），成本 = 订单上的落地成本 costPrice；加价率 = 售价/成本 − 1"],
        ["保留", "状态 Confirmed/Abnormal/Preparing/Completed；剔除 Transfer/LockStock、DC Temu、公司间往来"],
        ["另列", "清仓 SKU（低周转清单）与极端值（加价率 < −50% 或 > 300%）不进主统计"],
        ["分位数", "P10–P90 按销售额加权"],
        ["客户分层", "大客户 = 近 12 个月销售额 Top10 + Chain Store / National Chain / Important；其他 = Employee；其余为中小客户"],
        ["价格弹性", "同一 SKU 不同价位下 log(数量) 对 log(价格/中位价) 的合并斜率；受批量折扣影响（大单本就更便宜），不作需求弹性解读"],
    ] + [[k, v] for k, v in stats.items()]:
        readme.append(row)
    readme.column_dimensions["A"].width = 18
    readme.column_dimensions["B"].width = 100
    sheet(wb, "分组汇总", unit_rows)
    sheet(wb, "按品类", group_rows)
    sheet(wb, "按产地", origin_rows)
    sheet(wb, "月度趋势", month_rows)
    sheet(wb, "客户分层名单", tier_rows)
    sheet(wb, "两条参照线", cust_rows)
    sheet(wb, "同SKU配对", pair_rows)
    sheet(wb, "中小客户-订单规模", size_rows)
    sheet(wb, "中小客户-下单来源", source_rows)
    sheet(wb, "中小客户-账期", term_rows)
    sheet(wb, "进口日化-按品牌", brand_rows)
    sheet(wb, "进口日化-按品牌复购率", brand_repeat)
    sheet(wb, "进口日化-按品牌订单规模", brand_sizes)
    sheet(wb, "中小客户-月度", sme_month_rows)
    sheet(wb, "前30客户", top_cust)
    sheet(wb, "竞争力指标", comp_rows)
    sheet(wb, "复购率", repeat_rows)
    sheet(wb, "同比", yoy_rows)
    if policy:
        sheet(wb, "pfa价目表", [{"unit": u, **v} for u, v in policy.items() if u in MAIN_UNITS])
        sheet(wb, "模拟-按客户层", summary["simulation"]["byTier"])
        sheet(wb, "模拟-进口日化按品牌", summary["simulation"]["byBrand"])
        sheet(wb, "模拟-进口日化按品牌按订单规模", summary["simulation"]["byBrandSize"])
        sheet(wb, "模拟-中小客户按订单规模", summary["simulation"]["bySize"])
        sheet(wb, "模拟-MSRP与底线冲突", summary["simulation"]["conflicts"])
        sheet(wb, "模拟-按付款方式", summary["simulation"]["byPayment"])
    sheet(wb, "品类映射", cat_rows)
    sheet(wb, "成本是否随单变化", cost_drift["examples"])
    sheet(wb, "清仓与极端值", flagged[:20000])
    sheet(wb, "ERP毛利不一致", erp_off[:2000])
    sheet(wb, "剔除记录", [d for d in dropped if WINDOW[0] <= (d.get("date") or "") < WINDOW[1]][:5000])
    path = args.out / "markup-analysis.xlsx"
    with open(args.out / "lines.csv", "w", newline="", encoding="utf-8-sig") as f:
        cols = list(win_all[0].keys()) if win_all else []
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(win_all)
    wb.save(path)
    print(f"写出 {path}")
    print(json.dumps({k: summary[k] for k in ("stats", "checks")}, ensure_ascii=False, indent=1, default=str))
    return 0


def _order_amounts(lines):
    out = Counter()
    for l in lines:
        out[l["orderId"]] += l["revenue"]
    return out


def _cost_drift(lines: list[dict]) -> dict:
    """Does costPrice change across a SKU's orders? If it never does, it's the
    product's current cost stamped on old orders, not the cost at the time."""
    skus = by(lines, lambda l: l["sku"])
    multi = {s: ls for s, ls in skus.items() if len({l["month"] for l in ls}) >= 3}
    varying = {s: ls for s, ls in multi.items() if len({round(l["cost"], 4) for l in ls}) > 1}
    examples = []
    for s, ls in sorted(varying.items(), key=lambda kv: -len(kv[1]))[:30]:
        for m, ml in sorted(by(ls, lambda l: l["month"]).items()):
            examples.append({"sku": s, "month": m, "costs": ", ".join(sorted({f"{l['cost']:.4f}" for l in ml}))})
    return {"skusSoldIn3+Months": len(multi), "withCostChange": len(varying), "examples": examples}


if __name__ == "__main__":
    sys.exit(main())
