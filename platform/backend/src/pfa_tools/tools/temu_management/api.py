"""/api/temu_management — what the SvelteKit pages call."""

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response
from pydantic import ValidationError

from pfa_tools.core import jobs
from pfa_tools.core.i18n import field, tr
from pfa_tools.integrations.my168.auth import sessions
from pathlib import Path

from pfa_tools.tools.temu_management import catalog, export, packing, service, sheet, specs, store
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management.settings import Settings

router = APIRouter(prefix="/api/temu_management", tags=["temu_management"])
TOOL = "temu_management"


@router.get("/meta")
def meta() -> dict:
    running = jobs.running(TOOL)
    s = settings_mod.load()
    return {
        "my168_logged_in": sessions.logged_in,
        "running": running.as_dict() if running else None,
        "db_path": str(store.path()),
        "sheet_url": s.sheet_url,
        "specs_on": s.specs_on,
        "specs_pending": sum(1 for l in store.listings() if l["in_sheet"] and l["spec_dirty"]),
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


@router.get("/orders")
def list_orders(days: int = 30) -> list[dict]:
    return service.orders(max(1, min(days, 365)))


@router.post("/sync")
def sync_sheet() -> dict:
    """Read the Google Sheet now (no my168 login)."""
    try:
        return service.sync_sheet()
    except (sheet.SheetError, catalog.CatalogError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/fetch")
def fetch() -> dict:
    if jobs.running(TOOL):
        return jobs.running(TOOL).as_dict()  # type: ignore[union-attr]
    return jobs.start(TOOL, tr("刷新 Temu 数据", "Refresh Temu data"), lambda j: service.pull(j.progress)).as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, tr("没有这个任务", "No such job"))
    return job.as_dict()


@router.patch("/listings/{listing_id}")
def edit_listing(listing_id: int, body: dict = Body(...)) -> dict:
    try:
        listing, changes = store.edit_listing(listing_id, body)
    except KeyError:
        raise HTTPException(404, tr(f"没有这个 listing：{listing_id}", f"No such listing: {listing_id}"))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    status = service.after_edit(listing, changes)
    return {**(store.listing(listing_id) or listing), "sheet": status}


@router.post("/specs/push-all")
def specs_push_all() -> dict:
    """Write every listing's size and weight to the sheet's Listing Specs tab."""
    try:
        return service.push_all()
    except specs.SpecsError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, tr(f"写入表格失败：{exc}", f"Writing to the sheet failed: {exc}"))


@router.post("/specs/sync")
def specs_sync() -> dict:
    try:
        return service.sync_specs()
    except specs.SpecsError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, tr(f"和表格同步失败：{exc}", f"Syncing with the sheet failed: {exc}"))


@router.get("/specs/script")
def specs_script() -> dict:
    """The Apps Script to paste into the sheet."""
    return {"code": (Path(__file__).parent / "apps_script" / "Code.gs").read_text(encoding="utf-8")}


@router.get("/listings/{listing_id}/pack")
def pack(listing_id: int, sets: int = 1) -> dict:
    """How to pack `sets` sets of this listing for the least billable weight."""
    l = store.listing(listing_id)
    if l is None:
        raise HTTPException(404, tr(f"没有这个 listing：{listing_id}", f"No such listing: {listing_id}"))
    size = (l["length_in"], l["width_in"], l["height_in"])
    if any(d is None or d <= 0 for d in size) or (l["weight_lb"] is None and l["weight_oz"] is None):
        raise HTTPException(400, tr("这个 listing 还没填完整的尺寸和重量，请先在 Listing 管理里填写。",
                                    "This listing has no full size and weight yet; fill them in on the Listings page first."))
    if not 1 <= sets <= 500:
        raise HTTPException(422, tr("套数要在 1–500 之间", "Sets must be between 1 and 500"))
    weight = (l["weight_lb"] or 0) + (l["weight_oz"] or 0) / 16
    try:
        return packing.plan(sets, size, weight, settings_mod.load().limits)
    except ValueError as exc:
        raise HTTPException(422, tr(f"装不了：{exc}", f"Cannot pack: {exc}"))


@router.get("/listings/{listing_id}/edits")
def listing_edits(listing_id: int) -> list[dict]:
    return store.edits(listing_id)


@router.get("/edits")
def all_edits(limit: int = 500) -> list[dict]:
    return store.edits(None, limit)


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
    stamp = ((out["pull"] or {}).get("pulled_at") or "")[:10] or "catalog"
    name = tr("Temu库存与Listing", "Temu-stock-and-listings") + f"_{stamp}.xlsx"
    return Response(
        export.workbook(out),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
