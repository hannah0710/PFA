"""/api/temu_management/shipping — the 发货 → my168 and my168 商品 pages.

Jobs run under their own tool name (one shipping job at a time; Temu 管理's
page banner only follows its own pull); their status is
/api/temu_management/jobs/{id}, the settings are Temu 管理's own, and both
share the one my168 login.
"""

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.responses import Response

from pfa_tools.core import jobs
from pfa_tools.core.i18n import tr
from pfa_tools.integrations.my168.auth import sessions
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management.shipping import export, my168_template, service, store
from pfa_tools.tools.temu_management.shipping.models import Batch

router = APIRouter(prefix="/api/temu_management/shipping", tags=["temu_management"])
TOOL = "temu_shipping"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD = 40 * 1024 * 1024


def _attachment(data: bytes, name: str, media: str = XLSX) -> Response:
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


async def _read(upload: UploadFile) -> bytes:
    data = await upload.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, tr("文件太大", "File too large"))
    return data


def _load(batch_id: str) -> Batch:
    try:
        return store.load(batch_id)
    except FileNotFoundError:
        raise HTTPException(404, tr("找不到这一批", "No such batch"))


def _view(batch: Batch) -> dict:
    out = batch.model_dump(mode="json")
    out.pop("stock", None)
    for o, raw in zip(batch.orders, out["orders"]):
        raw["blocked"] = service.ready(batch, o)
        raw["needs"] = service.needs(batch, o)
        raw["stock"] = {sku: batch.stock.get(sku, {}) for sku in raw["needs"]}
    active = [o for o in batch.orders if not o.skip]
    out["counts"] = {
        "orders": len(active),
        # Orders my168 already has need neither a label nor a warehouse here.
        "no_package": sum(1 for o in active if not o.imported and not o.package.weight_oz),
        "no_warehouse": sum(1 for o in active if not o.imported and not o.warehouse),
        "tracking": sum(1 for o in active if o.tracking),
        "labels": sum(1 for o in active if o.label_pages),
        "ready": sum(1 for o in active if not service.ready(batch, o)),
        # Ready and not done yet: what 「导入订单 + 上传面单」 would send. A batch
        # can hold orders an earlier batch already labeled, so not ready − labeled.
        "to_submit": sum(1 for o in active if not service.ready(batch, o) and not o.labeled),
        "imported": sum(1 for o in active if o.imported),
        "labeled": sum(1 for o in active if o.labeled),
        "confirmed": sum(1 for o in active if o.confirmed),
        "errors": sum(1 for o in active if o.error),
    }
    return out


def _start(label: str, work) -> dict:
    running = jobs.running(TOOL)
    if running:
        raise HTTPException(409, tr(f"「{running.label}」还在进行，请等它结束。",
                                    f"\"{running.label}\" is still running; wait for it to finish."))
    return jobs.start(TOOL, label, work).as_dict()


@router.get("/meta")
def meta() -> dict:
    running = jobs.running(TOOL)
    return {
        "my168_logged_in": sessions.logged_in,
        "running": running.as_dict() if running else None,
        "warehouses": list(settings_mod.load().warehouse_points()),
    }


# --- batches ------------------------------------------------------------------


@router.get("/batches")
def list_batches() -> list[dict]:
    return store.list_batches()


@router.post("/batches")
async def create_batch(file: UploadFile = File(...)) -> dict:
    try:
        batch = service.create_batch(await _read(file), file.filename or "orders.xlsx")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _view(batch)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str) -> dict:
    return _view(_load(batch_id))


@router.patch("/batches/{batch_id}/orders/{order_id}")
def patch_order(batch_id: str, order_id: str, body: dict = Body(...)) -> dict:
    _load(batch_id)
    try:
        return _view(service.update_order(batch_id, order_id, body))
    except KeyError:
        raise HTTPException(404, tr("这一批里没有这张单", "No such order in this batch"))


@router.post("/batches/{batch_id}/refresh")
def refresh(batch_id: str) -> dict:
    _load(batch_id)
    return _view(service.refresh(batch_id))


@router.post("/batches/{batch_id}/prepare")
def prepare(batch_id: str, stock: bool = True) -> dict:
    _load(batch_id)
    return _start(tr("读取 my168 商品、库存，算面单、分仓", "my168 products and stock, labels, warehouses"),
                  lambda j: service.prepare(batch_id, stock, j.progress) and None)


@router.post("/batches/{batch_id}/labels")
async def attach_labels(
    batch_id: str,
    pdf: Optional[UploadFile] = File(None),
    report: Optional[UploadFile] = File(None),
) -> dict:
    _load(batch_id)
    try:
        batch = service.attach_labels(
            batch_id,
            await _read(pdf) if pdf else None,
            await _read(report) if report else None,
            (report.filename or "") if report else "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # a PDF pypdf can't read
        raise HTTPException(400, tr(f"读不了这个文件：{exc}", f"Can't read this file: {exc}"))
    return _view(batch)


@router.get("/batches/{batch_id}/purchase-list")
def purchase_list(batch_id: str) -> Response:
    batch = _load(batch_id)
    return _attachment(export.purchase_list(batch), tr("面单购买清单", "label-purchase-list") + f"_{batch_id}.xlsx")


@router.get("/batches/{batch_id}/my168-import")
def my168_import(batch_id: str) -> Response:
    """The import file for the orders that are ready (for a manual upload)."""
    batch = _load(batch_id)
    orders = [o for o in batch.orders if not service.ready(batch, o)]
    xlsx = export.order_import(batch, settings_mod.load().shop_name, orders, my168_template.saved())
    return _attachment(xlsx, f"my168-orders_{batch_id}.xlsx")


@router.get("/batches/{batch_id}/labels.pdf")
def ready_labels(batch_id: str) -> Response:
    batch = _load(batch_id)
    orders = [o for o in batch.orders if not service.ready(batch, o)]
    if not orders:
        raise HTTPException(404, tr("没有可用的面单", "No labels ready"))
    return _attachment(service.label_pdf(batch, orders), f"labels_{batch_id}.pdf", "application/pdf")


@router.post("/batches/{batch_id}/submit")
def submit(batch_id: str) -> dict:
    _load(batch_id)
    return _start(tr("导入订单和面单到 my168", "Import orders and labels into my168"),
                  lambda j: service.submit(batch_id, j.progress) and None)


@router.post("/batches/{batch_id}/confirm")
def confirm(batch_id: str, body: dict = Body(default={})) -> dict:
    _load(batch_id)
    ids = body.get("order_ids")
    return _start(tr("推送给仓库", "Send to the warehouse"),
                  lambda j: service.confirm(batch_id, ids, j.progress) and None)


# --- the listings' my168 products ---------------------------------------------


@router.get("/products")
def get_products() -> dict:
    return service.last_products_check() or {}


@router.post("/products/check")
def check_products() -> dict:
    return _start(tr("对比 listing 和 my168 商品", "Compare listings with my168 products"),
                  lambda j: service.check_products(j.progress) and None)


@router.post("/products/create")
def create_products(body: dict = Body(...)) -> dict:
    ids = [str(x) for x in body.get("sku_ids") or []]
    if not ids:
        raise HTTPException(400, tr("没有选要创建的 SKU", "No SKUs chosen"))
    return _start(tr("在 my168 创建商品", "Create products in my168"),
                  lambda j: service.create_products(ids, j.progress) and None)
