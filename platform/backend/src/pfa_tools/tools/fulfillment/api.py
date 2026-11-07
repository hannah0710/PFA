"""/api/fulfillment — what the SvelteKit pages call."""

from datetime import date
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from pydantic import ValidationError

from pfa_tools.core import jobs
from pfa_tools.core.i18n import field, tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.ids import WAREHOUSES
from pfa_tools.tools.fulfillment import arrived, export, runs, service
from pfa_tools.tools.fulfillment import settings as settings_mod
from pfa_tools.tools.fulfillment.settings import Settings

router = APIRouter(prefix="/api/fulfillment", tags=["fulfillment"])
TOOL = "fulfillment"


def _run_id(run: Optional[str], warehouse: Optional[str]) -> str:
    run_id = run or runs.latest(warehouse)
    if not run_id:
        raise HTTPException(404, tr("还没有拉过数据", "Nothing pulled yet"))
    return run_id


def _result(run_id: str, window: Optional[int], sort: Optional[str], settings: Optional[Settings] = None) -> dict:
    try:
        return service.result(run_id, settings, window_days=window, sort=sort)
    except FileNotFoundError:
        raise HTTPException(404, tr(f"找不到这次拉取：{run_id}", f"No such pull: {run_id}"))


@router.get("/meta")
def meta() -> dict:
    return {
        "warehouses": list(WAREHOUSES),
        "logged_in": tokens.logged_in,
        "running": (jobs.running(TOOL).as_dict() if jobs.running(TOOL) else None),
        "settings_groups": [
            {"group": field(fields[0][1])["group"], "fields": [{"name": n, **field(meta)} for n, meta in fields]}
            for _, fields in settings_mod.fields_by_group()
        ],
    }


@router.get("/runs")
def list_runs(warehouse: Optional[str] = None) -> list[dict]:
    return runs.list_runs(warehouse)


@router.get("/result")
def result(
    run: Optional[str] = None,
    warehouse: Optional[str] = None,
    window: Optional[int] = Query(None, ge=1, le=120),
    sort: Optional[str] = Query(None, pattern="^(ship_date|big_customer_cancel)$"),
) -> dict:
    return _result(_run_id(run, warehouse), window, sort)


@router.post("/trial")
def trial(
    body: dict = Body(...),
    run: Optional[str] = None,
    warehouse: Optional[str] = None,
) -> dict:
    """The result under unsaved settings, for the settings page's 试算."""
    try:
        settings = Settings.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False))
    out = _result(_run_id(run, warehouse), None, None, settings)
    saved = _result(_run_id(run, warehouse), None, None)
    return {"trial": out["summary"], "saved": saved["summary"]}


@router.post("/fetch")
def fetch(body: dict = Body(...)) -> dict:
    warehouse = body.get("warehouse")
    if warehouse not in WAREHOUSES:
        raise HTTPException(400, tr(f"不支持的仓库：{warehouse}", f"Unsupported warehouse: {warehouse}"))
    if jobs.running(TOOL):
        return jobs.running(TOOL).as_dict()
    job = jobs.start(TOOL, tr(f"拉取 {warehouse}", f"Pull {warehouse}"), lambda j: service.pull(warehouse, j))
    return job.as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, tr("没有这个任务", "No such job"))
    return job.as_dict()


@router.get("/arrived")
def get_arrived(warehouse: str) -> dict:
    text = arrived.load_text(warehouse)
    parsed = arrived.parse(text)
    return {"text": text, "entries": len(parsed.entries), "errors": [{"line": n, "text": t} for n, t in parsed.errors]}


@router.put("/arrived")
def put_arrived(body: dict = Body(...)) -> dict:
    warehouse = body.get("warehouse")
    if warehouse not in WAREHOUSES:
        raise HTTPException(400, tr(f"不支持的仓库：{warehouse}", f"Unsupported warehouse: {warehouse}"))
    text = str(body.get("text") or "")
    arrived.save_text(warehouse, text)
    return get_arrived(warehouse)


@router.get("/settings")
def get_settings() -> dict:
    return {"current": settings_mod.load().model_dump(), "defaults": Settings().model_dump()}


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
def export_xlsx(
    version: str = Query("warehouse", pattern="^(warehouse|sales)$"),
    run: Optional[str] = None,
    warehouse: Optional[str] = None,
    window: Optional[int] = Query(None, ge=1, le=120),
    sort: Optional[str] = Query(None, pattern="^(ship_date|big_customer_cancel)$"),
) -> Response:
    out = _result(_run_id(run, warehouse), window, sort)
    data = export.warehouse_workbook(out) if version == "warehouse" else export.sales_workbook(out)
    label = tr("仓库版", "warehouse") if version == "warehouse" else tr("销售版", "sales")
    name = f"{out['run']['warehouse']}_" + tr("履约建议", "fulfillment") + f"_{label}_{out['run']['as_of']}.xlsx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
