"""What the shipping API and CLI call: a batch of TEMU orders through to the
warehouse, and creating the listings' my168 products.

Uses the rest of Temu 管理: the listings (and their real per-set size and
weight) from ../store.py, my168 stock via ../source.py, the packing of
../packing.py, the my168 login shared with the stock pull.
"""

import json
import time
from datetime import datetime
from typing import Callable, Optional

from pfa_tools.core.config import tool_dir
from pfa_tools.core.i18n import tr
from pfa_tools.integrations.my168.auth import sessions
from pfa_tools.integrations.my168.client import My168Client, My168Error
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management import source
from pfa_tools.tools.temu_management import store as catalog_store
from pfa_tools.tools.temu_management.shipping import export, label_size, labels, my168_template, products, report, store, tables
from pfa_tools.tools.temu_management.shipping import warehouse as wh
from pfa_tools.tools.temu_management.shipping.models import Batch, Order, Package

#: After a label upload, how often and how far apart to look for my168 attaching it.
LABEL_CHECKS = 5
LABEL_CHECK_SECONDS = 4.0
#: The same for finding an order just imported.
IMPORT_CHECKS = 5
IMPORT_CHECK_SECONDS = 3.0

Progress = Callable[[str, int, int], None]
G_PER_LB = 453.59237


def _noop(stage: str, done: int = 0, total: int = 0) -> None:
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def my168_client(progress: Progress = _noop) -> My168Client:
    progress(tr("登录 my168（请在弹出的 Chrome 窗口里登录）", "Logging in to my168 (sign in in the Chrome window that opens)"), 0, 0)
    return My168Client(sessions.get(), concurrency=settings_mod.load().concurrency)


def _guard(fn):
    """Forget a rejected my168 login, so the next try signs in again."""
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except My168Error as exc:
            if exc.is_auth_error:
                sessions.forget()
                raise RuntimeError(tr("my168 登录已失效，请再试一次（会重新弹出登录窗口）。",
                                      "The my168 login expired; try again (the login window opens again).")) from exc
            raise
    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


# --- batches -----------------------------------------------------------------


def create_batch(data: bytes, filename: str) -> Batch:
    try:
        orders = report.parse(data, filename)
    except ValueError:
        raise ValueError(tr("这不像 TEMU 导出的订单表：找不到「Order ID」表头。",
                            "This doesn't look like a TEMU order export: no \"Order ID\" header."))
    if not orders:
        raise ValueError(tr("表里没有待发货的订单。", "No orders left to ship in this file."))
    batch = Batch(id=store.new_id(), created_at=_now(), report_name=filename, orders=orders)
    recompute_packages(batch)
    store.save(batch)
    store.save_file(batch.id, "report" + (".csv" if filename.lower().endswith(".csv") else ".xlsx"), data)
    return batch


def stock_by_warehouse(rows: list[dict], wanted: Optional[set[str]] = None) -> dict[str, dict[str, float]]:
    """Retail SKU (upper) → {warehouse: pieces it can ship} — e-commerce
    available plus wholesale available (source.stock_rows rows)."""
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        sku = str(r.get("retail_sku") or "").strip().upper()
        if not sku or (wanted is not None and sku not in wanted):
            continue
        per = out.setdefault(sku, {})
        per[r["warehouse"]] = per.get(r["warehouse"], 0) + (r.get("retail_available") or 0) + (r.get("wholesale_available") or 0)
    return out


@_guard
def prepare(batch_id: str, read_stock: bool = True, progress: Progress = _noop) -> Batch:
    """Read the shop's products (what each TEMU SKU ships) and the piece
    weights from my168, which orders my168 already has, and — with
    read_stock — the stock; then work out every label and warehouse."""
    batch = store.load(batch_id)
    with my168_client(progress) as client:
        progress(tr("读取 my168 商品", "Reading my168 products"), 0, 0)
        found = {str(p.get("number") or "").strip(): p for p in client.online_products()}
        sku_ids = sorted({l.sku_id for o in batch.orders for l in o.lines})
        batch.missing_skus = [s for s in sku_ids if s not in found]
        # my168's piece weights are only a fallback for listings the sheet
        # has no weight for, and each lookup is slow (~18 s): ask only for those.
        listings = _listings_by_sku_id()
        need_weight = [sid for sid in sku_ids
                       if sid in found and (sid not in listings or _set_weight_lb(listings[sid]) is None)]
        numbers = sorted({str(s.get("productNumber") or "") for sid in need_weight
                          for s in found[sid].get("subs") or []})
        weights: dict[str, float] = {}

        def piece_weight(number: str) -> tuple[str, float, str]:
            try:
                p = client.product_by_number(number) or {}
            except My168Error as exc:
                if exc.is_auth_error:
                    raise
                return number, 0.0, str(exc)  # only a fallback; not fatal
            items = p.get("items") or []
            kg = float(items[0].get("weight") or 0) if items else 0
            ok = kg > 0 and (items[0].get("weightUnitCode") or "kg") == "kg"
            return number, round(kg * 1000, 1) if ok else 0.0, ""

        if numbers:
            progress(tr("读取单件重量", "Reading piece weights"), 0, len(numbers))
            for number, grams, error in client.map(
                    piece_weight, numbers,
                    lambda done, total: progress(tr("读取单件重量", "Reading piece weights"), done, total)):
                if error:
                    batch.log.append(f"{_now()} {number}: {error}")
                elif grams:
                    weights[number.upper()] = grams
        batch.sku_map = {
            sid: [{
                "retail": str(s.get("productNumber") or ""),
                "item": products.base_item(str(s.get("productNumber") or "")),
                "quantity": int(s.get("quantity") or 0),
                "name": s.get("productName") or "",
                "unit_weight_g": weights.get(str(s.get("productNumber") or "").upper(), 0),
            } for s in found[sid].get("subs") or []]
            for sid in sku_ids if sid in found
        }
        # Orders handled already (by hand or an earlier batch) show as such
        # before anyone buys a second label for them.
        for i, o in enumerate(batch.orders):
            progress(tr("检查订单是否已在 my168", "Checking which orders are already in my168"), i, len(batch.orders))
            _sync_status(o, client.order_by_number(o.order_id))
        if read_stock:
            wanted = {r["retail"].upper() for comps in batch.sku_map.values() for r in comps}
            progress(tr("读取 my168 库存", "Reading my168 stock"), 0, len(wanted))
            rows = source.read_stock(client, numbers=sorted(wanted), progress=lambda done, total: progress(
                tr("读取 my168 库存", "Reading my168 stock"), done, total))
            batch.stock = stock_by_warehouse(rows, wanted)
            batch.stock_at = _now()
    recompute_packages(batch)
    assign_warehouses(batch)
    batch.log.append(f"{_now()} prepare")
    store.save(batch)
    return batch


def needs(batch: Batch, order: Order) -> dict[str, int]:
    """Retail SKU → pieces this order ships ({} if a SKU isn't mapped)."""
    out: dict[str, int] = {}
    for line in order.lines:
        comps = batch.sku_map.get(line.sku_id)
        if not comps:
            return {}
        for c in comps:
            key = c["retail"].upper()
            out[key] = out.get(key, 0) + line.quantity * c["quantity"]
    return out


def _listings_by_sku_id() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for l in catalog_store.listings():
        sku_id = str(l.get("temu_sku_id") or "").strip()
        # A listing still in the sheet wins over one deleted from it.
        if sku_id and (sku_id not in out or l.get("in_sheet")):
            out[sku_id] = l
    return out


def _set_weight_lb(l: dict) -> Optional[float]:
    if l.get("weight_lb") is None and l.get("weight_oz") is None:
        return None
    return (l.get("weight_lb") or 0) + (l.get("weight_oz") or 0) / 16


def recompute_packages(batch: Batch) -> None:
    """Every label not typed in by hand, from the listings' real sizes."""
    s = settings_mod.load()
    listings = _listings_by_sku_id()
    for o in batch.orders:
        if o.package.source == "manual":
            continue
        items: list[label_size.Item] = []
        unknown = []
        for line in o.lines:
            l = listings.get(line.sku_id)
            if l is None:
                unknown.append(line.sku_id)
                continue
            comps = batch.sku_map.get(line.sku_id) or []
            my168_g = sum((c.get("unit_weight_g") or 0) * c["quantity"] for c in comps)
            size = (l.get("length_in"), l.get("width_in"), l.get("height_in"))
            items.append(label_size.Item(
                sku_id=line.sku_id, sets=line.quantity, name=l.get("name") or line.sku_id,
                size=None if any(d is None for d in size) else size,  # type: ignore[arg-type]
                weight_lb=_set_weight_lb(l),
                fallback_weight_lb=(my168_g / G_PER_LB) if comps and all(c.get("unit_weight_g") for c in comps) else None,
            ))
        if unknown:
            o.package = Package(problem=tr(
                f"Listing 表里没有这个 SKU ID：{', '.join(unknown)}（先在顶部「只同步表格」）",
                f"No listing has this SKU ID: {', '.join(unknown)} (sync the sheet at the top first)"))
            continue
        lab = label_size.label(items, s)
        o.package = Package(length_in=lab.length_in, width_in=lab.width_in, height_in=lab.height_in,
                            weight_oz=lab.weight_oz, problem=lab.problem, detail=lab.detail)


def assign_warehouses(batch: Batch) -> None:
    """Warehouses for orders not chosen by hand, oldest order first, spending
    a copy of the stock as it goes."""
    points = settings_mod.load().warehouse_points()
    left = {sku: dict(per) for sku, per in batch.stock.items()}
    # Hand-picked orders use their stock first.
    for o in batch.orders:
        if not o.skip and o.warehouse_source == "manual" and o.warehouse:
            for sku, qty in needs(batch, o).items():
                left.setdefault(sku, {})[o.warehouse] = left.get(sku, {}).get(o.warehouse, 0) - qty
    for o in sorted(batch.orders, key=lambda o: o.purchase_date):
        if o.skip or o.warehouse_source == "manual":
            continue
        if o.imported:
            # my168 has it; it takes no stock here. A warehouse chosen here
            # before the import (the one it went in with) is kept.
            o.warehouse_note = tr("已在 my168", "Already in my168")
            continue
        need = needs(batch, o)
        if not need:
            o.warehouse, o.warehouse_source, o.warehouse_note = "", "", tr("SKU 未映射，无法分仓", "SKU not mapped; can't choose")
        elif not batch.stock_at:
            o.warehouse, o.warehouse_source, o.warehouse_note = "", "", tr("还没读库存", "Stock not read yet")
        else:
            for sku in need:
                left.setdefault(sku, {})
            choice = wh.choose(need, o.state, left, points)
            o.warehouse, o.warehouse_source, o.warehouse_note = choice.warehouse, "auto" if choice.warehouse else "", choice.note


def update_order(batch_id: str, order_id: str, patch: dict) -> Batch:
    batch = store.load(batch_id)
    o = batch.order(order_id)
    if o is None:
        raise KeyError(order_id)
    if "skip" in patch:
        o.skip = bool(patch["skip"])
    if "warehouse" in patch:
        o.warehouse = str(patch["warehouse"] or "")
        o.warehouse_source = "manual" if o.warehouse else ""
        o.warehouse_note = tr("手动选择", "Chosen by hand") if o.warehouse else ""
    if "package" in patch:
        if patch["package"] is None:  # back to computed
            o.package = Package()
            recompute_packages(batch)
        else:
            p = patch["package"]
            o.package = Package(
                length_in=float(p.get("length_in") or 0), width_in=float(p.get("width_in") or 0),
                height_in=float(p.get("height_in") or 0), weight_oz=float(p.get("weight_oz") or 0),
                source="manual", detail=tr("手动填写", "Typed in by hand"),
            )
    if "tracking" in patch:
        o.tracking = str(patch["tracking"] or "").strip()
    if any(k in patch for k in ("skip", "warehouse")):
        assign_warehouses(batch)
    store.save(batch)
    return batch


def refresh(batch_id: str) -> Batch:
    """Re-work labels and warehouses after listing sizes or settings changed."""
    batch = store.load(batch_id)
    recompute_packages(batch)
    assign_warehouses(batch)
    store.save(batch)
    return batch


# --- labels ------------------------------------------------------------------


def attach_labels(batch_id: str, pdf: Optional[bytes], report_data: Optional[bytes], report_name: str = "") -> Batch:
    """Tracking numbers from an export taken after buying labels, then which
    page of the merged label PDF is whose."""
    batch = store.load(batch_id)
    if report_data:
        try:
            numbers = report.tracking_numbers(report_data, report_name)
        except ValueError:
            raise ValueError(tr("第二份订单表读不出来：找不到「Order ID」表头。",
                                "Can't read the second order export: no \"Order ID\" header."))
        for o in batch.orders:
            if numbers.get(o.order_id) and not o.imported:
                o.tracking = numbers[o.order_id]
        store.save_file(batch.id, "report-labels" + (".csv" if report_name.lower().endswith(".csv") else ".xlsx"), report_data)
    if pdf:
        store.save_file(batch.id, "labels.pdf", pdf)
        batch.label_file = "labels.pdf"
    if batch.label_file:
        data = store.read_file(batch.id, batch.label_file)
        found, unmatched = labels.match(data, {o.order_id: o.tracking for o in batch.orders if o.tracking})
        for o in batch.orders:
            o.label_pages = found.get(o.order_id, [])
        batch.unmatched_pages = unmatched
    batch.log.append(f"{_now()} labels")
    store.save(batch)
    return batch


def label_pdf(batch: Batch, orders: list[Order]) -> bytes:
    pages = [p for o in orders for p in o.label_pages]
    return labels.pages_pdf(store.read_file(batch.id, batch.label_file), pages)


# --- my168 -------------------------------------------------------------------


def ready(batch: Batch, o: Order) -> str:
    """Why an order can't go to my168 yet ('' if it can)."""
    if o.skip:
        return tr("已排除", "Left out")
    if o.lines and any(l.sku_id in batch.missing_skus for l in o.lines):
        return tr("SKU 在 my168 还没有商品", "A SKU has no my168 product")
    if not o.warehouse:
        return tr("没选仓库", "No warehouse")
    if not o.tracking:
        return tr("没有 tracking number", "No tracking number")
    if not o.label_pages:
        return tr("面单 PDF 里找不到它", "Not found in the label PDF")
    return ""


def _sync_status(o: Order, found: Optional[dict]) -> None:
    if not found:
        return
    o.imported = True
    o.my168_id = found.get("id") or o.my168_id
    o.labeled = bool(found.get("waybillId"))
    o.confirmed = bool(found.get("confirmTime"))
    o.my168_status = found.get("statusName") or ""
    if o.labeled:
        o.error = ""  # an earlier import or label problem is settled


def _fail_rows(data: bytes) -> dict[str, str]:
    """Order Number → error text from my168's "error orders" file."""
    grid = tables.cells(data, "fail.xlsx")
    try:
        rows = tables.rows(grid, "Order Number")
    except ValueError:
        return {}
    out = {}
    for r in rows:
        number = tables.text(tables.pick(r, "Order Number"))
        msg = tables.text(tables.pick(r, "Error", "Errors", "Message", "Remarks", contains=["error", "错误", "fail", "message"]))
        if number:
            out[number] = msg or tr("my168 导入失败", "my168 refused the row")
    return out


@_guard
def submit(batch_id: str, progress: Progress = _noop) -> Batch:
    """Import the ready orders into my168 and upload their labels. Orders
    already in my168 are recognised by number and not imported twice."""
    batch = store.load(batch_id)
    s = settings_mod.load()
    with my168_client(progress) as client:
        candidates = [o for o in batch.orders if not o.skip and not ready(batch, o)]
        for i, o in enumerate(candidates):
            progress(tr("检查 my168 里是否已有", "Checking what my168 already has"), i, len(candidates))
            _sync_status(o, client.order_by_number(o.order_id))
        todo = [o for o in candidates if not o.imported]
        if todo:
            progress(tr("下载 my168 导入模板", "Downloading my168's import template"), 0, 0)
            template = client.order_template()
            my168_template.save(template)
            progress(tr("导入订单到 my168", "Importing orders into my168"), 0, 0)
            xlsx = export.order_import(batch, s.shop_name, todo, template)
            store.save_file(batch.id, "my168-import.xlsx", xlsx)
            result = client.import_orders(xlsx, f"temu-{batch.id}.xlsx") or {}
            failed = _fail_rows(client.download(result["failFileUrl"])) if result.get("failFileUrl") else {}
            for o in todo:
                o.error = failed.get(o.order_id, "")
            # An imported order can take a few seconds to be found. One given
            # up on here would get no label, so look again before that.
            for attempt in range(IMPORT_CHECKS):
                waiting = [o for o in todo if not o.imported and not o.error]
                if not waiting:
                    break
                if attempt:
                    time.sleep(IMPORT_CHECK_SECONDS)
                for i, o in enumerate(waiting):
                    progress(tr("核对导入结果", "Checking the import"), i, len(waiting))
                    _sync_status(o, client.order_by_number(o.order_id))
            for o in todo:
                if not o.imported and not o.error:
                    o.error = tr("导入后在 my168 里找不到这张单", "Not found in my168 after the import")
        need_label = [o for o in candidates if o.imported and not o.labeled]
        if need_label:
            progress(tr("上传面单", "Uploading labels"), 0, 0)
            answer = client.import_waybills(
                client.user_info().get("customerId") or "",
                [(f"temu-labels-{batch.id}.pdf", label_pdf(batch, need_label))],
            )
            # Kept for when a label isn't attached: my168's reply says why.
            said = json.dumps(answer, ensure_ascii=False, default=str)[:600]
            batch.log.append(f"{_now()} waybill import: {said}")
            # my168 attaches labels a few seconds after the upload.
            for attempt in range(LABEL_CHECKS):
                waiting = [o for o in need_label if not o.labeled]
                if not waiting:
                    break
                if attempt:
                    time.sleep(LABEL_CHECK_SECONDS)
                for i, o in enumerate(waiting):
                    progress(tr("核对面单", "Checking labels"), i, len(waiting))
                    _sync_status(o, client.order_by_number(o.order_id))
            for o in need_label:
                if not o.labeled:
                    o.error = o.error or tr(f"面单已上传，但 my168 还没把它挂到这张单上（my168 回复：{said}）",
                                            f"Label uploaded but my168 hasn't matched it to this order (my168 said: {said})")
    batch.log.append(f"{_now()} submit")
    store.save(batch)
    return batch


@_guard
def confirm(batch_id: str, order_ids: Optional[list[str]] = None, progress: Progress = _noop) -> Batch:
    """Hand imported, labelled orders to the warehouse (my168 "Confirm")."""
    batch = store.load(batch_id)
    with my168_client(progress) as client:
        todo = [o for o in batch.orders if o.imported and o.labeled and not o.confirmed and o.my168_id
                and (order_ids is None or o.order_id in order_ids)]
        if todo:
            progress(tr("推送给仓库", "Sending to the warehouse"), 0, len(todo))
            client.confirm_orders([o.my168_id for o in todo])
            for i, o in enumerate(todo):
                progress(tr("核对状态", "Checking status"), i, len(todo))
                _sync_status(o, client.order_by_number(o.order_id))
                if not o.confirmed:
                    o.error = tr("推送后 my168 状态没变，请到 my168 查看", "my168's status didn't change; check it in my168")
    batch.log.append(f"{_now()} confirm")
    store.save(batch)
    return batch


# --- the listings' my168 products ---------------------------------------------


def _products_path():
    return tool_dir("temu_management") / "my168_products.json"


def last_products_check() -> Optional[dict]:
    path = _products_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _save_check(out: dict) -> None:
    _products_path().write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


@_guard
def check_products(progress: Progress = _noop) -> dict:
    """The stored listings (sync the sheet first) against my168's products."""
    listings = catalog_store.listings()
    if not listings:
        raise RuntimeError(tr("还没读过 Temu 选品表，请先点顶部「只同步表格」。",
                              "The Temu sheet hasn't been read yet; use \"Sync sheet only\" at the top first."))
    with my168_client(progress) as client:
        progress(tr("读取 my168 商品", "Reading my168 products"), 0, 0)
        found = client.online_products()
        shops = client.shops()
    out = {"checked_at": _now(), "sync": catalog_store.last_sync(), "shops": shops,
           "rows": products.compare(listings, found)}
    _save_check(out)
    return out


@_guard
def create_products(sku_ids: list[str], progress: Progress = _noop) -> dict:
    """Create the chosen listings' products (still-missing ones only), as of
    the last check."""
    last = last_products_check()
    if not last:
        raise RuntimeError(tr("请先检查一次。", "Run a check first."))
    s = settings_mod.load()
    shop = next((x for x in last["shops"] if x.get("name") == s.shop_name), None)
    if shop is None:
        raise RuntimeError(tr(f"my168 里没有店铺「{s.shop_name}」，请在设置里改店铺名。",
                              f"my168 has no shop \"{s.shop_name}\"; fix the shop name in settings."))
    wanted = set(sku_ids)
    entries = [e for e in last["rows"] if e["status"] == products.MISSING and e["sku_id"] in wanted]
    with my168_client(progress) as client:
        existing = {str(p.get("number") or "") for p in client.online_products()}
        entries = [e for e in entries if e["sku_id"] not in existing]
        results = products.create(client, entries, shop["key"], progress)
        found = client.online_products()
    last.update(checked_at=_now(), rows=products.compare(catalog_store.listings(), found), results=results)
    _save_check(last)
    return last
