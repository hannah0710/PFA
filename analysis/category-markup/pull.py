"""Pull the US companies' wholesale orders, with lines and cost, for the markup study.

Attended: login opens Chrome and a person types the code (pfa_tools' auth).

1. OrderManage (biz.pfa.com/order/manage, /src/views/order/Manage.vue): the
   page's default filter and its lists (statuses, trade types, companies).
2. OrderPaged per company and month, created 2025-01-01 → today, every
   status — the headers are cheap, and status / trade type / customer are
   filtered later. Month by month because the page has a sales query time
   limit (enableSalesQueryTimeLimit): an empty month shows up as such.
3. OrderDetails for each order that can be a real sale (not cancelled, not
   DC Temu, wholesale), newest first so the 12-month window lands first.
   Slimmed to the fields the analysis reads, written 500 orders to a file
   under details/; a rerun with --run picks up where it stopped.
4. ProductPaged: the whole master (origin, category, price tiers).

    ./run.sh pull.py                  # new run under ~/.pfa-tools/pricing/runs/
    ./run.sh pull.py --run <run dir>  # resume one
    ./run.sh pull.py --probe          # model + one page only, to check fields
"""

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

from pfa_tools.core.config import DATA_DIR
from pfa_tools.integrations.pfa import endpoints as ep
from pfa_tools.integrations.pfa.auth import login
from pfa_tools.integrations.pfa.client import PfaClient
from pfa_tools.integrations.pfa.ids import CORP_MS, CORP_MT, CORP_NY, CUSTOMER_IDS

ORDER_MANAGE = f"{ep.BIZ_HOST}/Orders/OrderManage"
ORDER_PAGED = f"{ep.BIZ_HOST}/Orders/OrderPaged"

SINCE = "2025-01-01"
CHECKPOINT_EVERY = 500

#: Statuses with no sale behind them (enums.orderStatus; see restock/release_orders).
DEAD_STATUSES = {-5, -1, 0, 5}
#: Trade types that are stock moves, not sales (OrderManage's tradeTypes:
#: 0 Normal, 1 Exclusive, 2 Transfer, 3 LockStock, 6 Retail Purchase, 7 Production).
NOT_SALES = {2, 3}


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def write(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def corps(model: dict) -> list[tuple[str, str]]:
    """(name, id) of every company the page offers, MT and MS at least."""
    found: dict[str, str] = {}
    for key in ("corps", "corporations", "companies", "corpList"):
        for item in model.get(key) or []:
            cid = item.get("id") or item.get("key") or item.get("value")
            name = item.get("name") or item.get("text") or item.get("shortName") or cid
            if cid:
                found[str(cid)] = str(name)
    found.setdefault(CORP_MT, "MY TRADING INC")
    found.setdefault(CORP_MS, "MY SALES LLC")
    found.setdefault(CORP_NY, "NY (Onderdonk)")
    return [(name, cid) for cid, name in found.items()]


def months(since: str, until: str) -> list[tuple[str, str]]:
    """[begin, next month's begin) pairs covering since → until."""
    y, m = int(since[:4]), int(since[5:7])
    out = []
    while f"{y:04d}-{m:02d}-01" <= until:
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        out.append((f"{y:04d}-{m:02d}-01", f"{ny:04d}-{nm:02d}-01"))
        y, m = ny, nm
    return out


def headers(client: PfaClient, base: dict, raw: Path, probe: bool) -> dict[str, dict]:
    path = raw / "orders.json"
    saved = read(path, None)
    if saved and not probe:
        log(f"订单表头已存在：{len(saved['orders'])} 张")
        return saved["orders"]
    model = client.model(ORDER_MANAGE)
    write(raw / "order_manage_model.json", model)
    until = date.today().isoformat()
    orders: dict[str, dict] = {}
    queries = []
    for name, cid in corps(model):
        for begin, end in months(SINCE, until)[-1:] if probe else months(SINCE, until):
            flt = {**base, "corpId": cid, "statuses": [], "beginDate": begin, "endDate": end}
            try:
                rows = client.paged(ORDER_PAGED, flt, sort="createTime", order="desc",
                                    page_size=1 if probe else 200, max_pages=1 if probe else 500)
            except Exception as exc:
                if getattr(exc, "is_auth_error", False):
                    raise
                queries.append({"corp": name, "corpId": cid, "month": begin, "error": str(exc)})
                log(f"  {name} {begin[:7]}: 出错 {exc}")
                continue
            times = sorted(r.get("createTime") or "" for r in rows)
            queries.append({"corp": name, "corpId": cid, "month": begin, "count": len(rows),
                            "first": times[0] if times else None, "last": times[-1] if times else None})
            log(f"  {name} {begin[:7]}: {len(rows)} 张")
            for r in rows:
                orders.setdefault(r["id"], r)
    write(path, {"pulled_at": datetime.now().astimezone().isoformat(), "since": SINCE,
                 "until": until, "base_filter": base, "queries": queries, "orders": orders})
    return orders


def wanted(order: dict) -> bool:
    if order.get("status") in DEAD_STATUSES:
        return False
    if order.get("tradeType") in NOT_SALES:
        return False
    if order.get("customerId") == CUSTOMER_IDS["dc temu"]:
        return False
    return True


#: What the analysis reads off an OrderDetails line; the rest (per-warehouse
#: stocks, item units, properties, images) is ~95% of the response.
SUB_FIELDS = (
    "id", "productId", "number", "upc", "name", "englishName", "brandName", "originCode", "itemClassName",
    "quantity", "quantityTotal", "quantityReturn", "quantityShipped", "rate", "unitName",
    "price", "salePrice", "minPrice", "specialPrice", "discountedPrice", "totalPrice", "totalDiscountedPrice",
    "costPrice", "grossProfitRate", "landCostRecordId", "isExpectedLock", "lastBook", "lastQuote",
)


def slim(details: dict) -> dict:
    order = dict(details.get("order") or {})
    subs = order.pop("subs", None) or []
    order = {k: v for k, v in order.items()
             if not isinstance(v, (dict, list)) or k in ("orderServiceFees", "itemClassDiscounts")}
    order["subs"] = [{k: s.get(k) for k in SUB_FIELDS} for s in subs]
    customer = details.get("customer") or {}
    order["customer"] = {k: customer.get(k) for k in ("categoryName", "categoryType", "platformTypeName",
                                                       "countryCode", "createTime")}
    return {"order": order}


def details(client: PfaClient, orders: dict[str, dict], raw: Path) -> None:
    """Slimmed OrderDetails, one file per batch under details/ (resumable)."""
    folder = raw / "details"
    folder.mkdir(exist_ok=True)
    done = set()
    for f in folder.glob("*.json"):
        done.update(read(f, {}))
    todo = [o for o in orders.values() if wanted(o) and o["id"] not in done]
    todo.sort(key=lambda o: o.get("createTime") or "", reverse=True)
    log(f"订单明细：已有 {len(done)}，待拉 {len(todo)}（表头共 {len(orders)} 张）")
    part = len(list(folder.glob("*.json")))
    for start in range(0, len(todo), CHECKPOINT_EVERY):
        batch = todo[start:start + CHECKPOINT_EVERY]
        got = client.map(lambda o: slim(client.get(ep.ORDER_DETAILS, id=o["id"]) or {}), batch)
        part += 1
        write(folder / f"{part:05d}.json", {o["id"]: d for o, d in zip(batch, got)})
        log(f"  明细 {len(done) + start + len(batch)}/{len(done) + len(todo)}")


def load_details(raw: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in sorted((raw / "details").glob("*.json")):
        out.update(read(f, {}))
    return out


def products(client: PfaClient, raw: Path) -> None:
    path = raw / "products.json"
    if path.exists():
        return
    log("拉取商品主数据…")
    rows = client.paged(ep.PRODUCT_PAGED, client.default_filter(ep.PRODUCT_MANAGE),
                        sort="updateTime", order="desc", page_size=500)
    write(path, rows)
    log(f"  商品 {len(rows)} 个")


PRODUCT_FIELDS = ("id", "number", "name", "englishName", "brandName", "categoryCode", "categoryName",
                  "categoryEnglishName", "originCode", "originName", "corpId", "corpName", "enabled",
                  "salePrice", "saleMinPrice")


def products_extra(client: PfaClient, raw: Path) -> None:
    """The master as the page lists it holds only the login company's enabled
    products; orders also sell other companies' and disabled ones. Every
    company, enabled or not (filter.corpIds / filter.enabled), slimmed."""
    from pfa_tools.integrations.pfa.ids import CORP_PFA

    base = client.default_filter(ep.PRODUCT_MANAGE)
    found: dict[str, dict] = {}
    queries = []
    for label, corp_ids in (("全部", []), ("MT", [CORP_MT]), ("MS", [CORP_MS]), ("NY", [CORP_NY]),
                            ("PFA", [CORP_PFA])):
        for enabled in (None, False):
            flt = {**base, "corpIds": corp_ids, "enabled": enabled}
            try:
                rows = client.paged(ep.PRODUCT_PAGED, flt, sort="updateTime", order="desc", page_size=500)
            except Exception as exc:
                if getattr(exc, "is_auth_error", False):
                    raise
                queries.append({"label": label, "enabled": enabled, "error": str(exc)})
                log(f"  商品 {label} enabled={enabled}: 出错 {exc}")
                continue
            new = 0
            for r in rows:
                if r.get("id") and r["id"] not in found:
                    found[r["id"]] = {k: r.get(k) for k in PRODUCT_FIELDS}
                    new += 1
            queries.append({"label": label, "enabled": enabled, "count": len(rows), "new": new})
            log(f"  商品 {label} enabled={enabled}: {len(rows)} 个，新增 {new}")
    write(raw / "products_extra.json", {"queries": queries, "products": list(found.values())})
    log(f"补充主数据 {len(found)} 个")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, help="resume this run directory")
    ap.add_argument("--probe", action="store_true", help="model + one order per company")
    ap.add_argument("--products-extra", action="store_true",
                    help="only: every company's products, disabled too (needs --run)")
    args = ap.parse_args()

    run = args.run or DATA_DIR / "pricing" / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S")
    raw = run / ("probe" if args.probe else "raw")
    raw.mkdir(parents=True, exist_ok=True)
    log(f"数据目录 {run}")
    log("请在打开的 Chrome 里登录 biz.pfa.com …")
    with PfaClient(login()) as client:
        if args.products_extra:
            products_extra(client, raw)
            return 0
        base = client.default_filter(ORDER_MANAGE)
        orders = headers(client, base, raw, args.probe)
        if args.probe:
            sample = next(iter(orders.values()), None)
            if sample:
                write(raw / "sample_details.json", client.get(ep.ORDER_DETAILS, id=sample["id"]))
            log(f"探测完成，见 {raw}")
            return 0
        products(client, raw)
        details(client, orders, raw)
        log(f"完成，共 {client.requests} 个请求")
    return 0


if __name__ == "__main__":
    sys.exit(main())
