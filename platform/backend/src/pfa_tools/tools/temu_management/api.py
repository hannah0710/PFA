"""/api/temu_management — what the SvelteKit pages call."""

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response
from pydantic import ValidationError

from pfa_tools.core import jobs
from pfa_tools.core.i18n import field, tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.tools.temu_management import catalog, export, service, store
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management.settings import Settings

router = APIRouter(prefix="/api/temu_management", tags=["temu_management"])
TOOL = "temu_management"

#: An imported workbook is a few hundred KB; refuse anything absurd.
MAX_UPLOAD = 30 * 1024 * 1024


@router.get("/meta")
def meta() -> dict:
    running = jobs.running(TOOL)
    return {
        "logged_in": tokens.logged_in,
        "running": running.as_dict() if running else None,
        "db_path": str(store.path()),
        "settings_groups": [
            {"group": field(fields[0][1])["group"], "fields": [{"name": n, **field(meta)} for n, meta in fields]}
            for _, fields in settings_mod.fields_by_group()
        ],
    }


@router.get("/result")
def result(pull: Optional[int] = None) -> dict:
    if pull is not None and store.pull(pull) is None:
        raise HTTPException(404, tr(f"找不到这次拉取：{pull}", f"No such pull: {pull}"))
    return service.result(pull)


@router.get("/pulls")
def list_pulls() -> list[dict]:
    return store.pulls()


@router.post("/fetch")
def fetch() -> dict:
    if jobs.running(TOOL):
        return jobs.running(TOOL).as_dict()  # type: ignore[union-attr]
    if not store.products():
        raise HTTPException(400, tr("还没有导入 Temu 选品表，请先在“设置”里导入。",
                                    "No Temu catalog yet; import the workbook under Settings first."))
    return jobs.start(TOOL, tr("拉取 Temu SKU 库存", "Pull Temu SKU stock"), lambda j: service.pull(j.progress)).as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, tr("没有这个任务", "No such job"))
    return job.as_dict()


@router.post("/import")
async def import_catalog(request: Request) -> dict:
    """The workbook's bytes as the request body (no multipart needed)."""
    data = await request.body()
    if not data:
        raise HTTPException(400, tr("没有收到文件", "No file received"))
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, tr("文件太大", "File too large"))
    try:
        wb = catalog.read(data)
    except catalog.CatalogError as exc:
        raise HTTPException(400, tr(f"读不了这个表：{exc}", f"Cannot read this workbook: {exc}"))
    return store.import_workbook(wb)


@router.patch("/listings/{listing_no}")
def edit_listing(listing_no: int, body: dict = Body(...)) -> dict:
    try:
        return store.update_listing(listing_no, body)
    except KeyError:
        raise HTTPException(404, tr(f"没有 listing #{listing_no}", f"No listing #{listing_no}"))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/listings/{listing_no}/edits")
def listing_edits(listing_no: int) -> list[dict]:
    return store.edits(listing_no)


@router.get("/edits")
def all_edits(limit: int = 500) -> list[dict]:
    return store.edits(None, limit)


@router.get("/skus/{sku}/history")
def sku_history(sku: str) -> list[dict]:
    return store.history(sku.upper())


@router.get("/settings")
def get_settings() -> dict:
    return {"current": settings_mod.load().model_dump(mode="json"), "defaults": Settings().model_dump(mode="json")}


@router.put("/settings")
def put_settings(body: dict = Body(...)) -> dict:
    try:
        settings = Settings.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False))
    settings_mod.save(settings)
    return get_settings()


@router.post("/settings/reset")
def reset_settings() -> dict:
    settings_mod.reset()
    return get_settings()


@router.get("/export")
def export_xlsx(pull: Optional[int] = None) -> Response:
    out = service.result(pull)
    stamp = (out["pull"] or {}).get("pulled_at", "")[:10] or "catalog"
    name = tr("Temu库存与Listing", "Temu-stock-and-listings") + f"_{stamp}.xlsx"
    return Response(
        export.workbook(out),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
