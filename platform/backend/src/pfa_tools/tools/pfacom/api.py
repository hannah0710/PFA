"""/api/pfacom — what the SvelteKit pages call."""

from datetime import date
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response
from pydantic import ValidationError

from pfa_tools.core import jobs
from pfa_tools.core.i18n import field, tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.tools.pfacom import export, runs, service
from pfa_tools.tools.pfacom import settings as settings_mod
from pfa_tools.tools.pfacom.settings import Settings

router = APIRouter(prefix="/api/pfacom", tags=["pfacom"])
TOOL = "pfacom"


def _result(run: Optional[str], start: Optional[date], end: Optional[date]) -> dict:
    run_id = run or runs.latest()
    if not run_id:
        raise HTTPException(404, tr("还没有拉过数据", "Nothing pulled yet"))
    try:
        return service.result(run_id, start, end)
    except FileNotFoundError:
        raise HTTPException(404, tr(f"找不到这次拉取：{run_id}", f"No such pull: {run_id}"))


@router.get("/meta")
def meta() -> dict:
    return {
        "logged_in": tokens.logged_in,
        "running": (jobs.running(TOOL).as_dict() if jobs.running(TOOL) else None),
        "settings_groups": [
            {"group": field(fields[0][1])["group"], "fields": [{"name": n, **field(meta)} for n, meta in fields]}
            for _, fields in settings_mod.fields_by_group()
        ],
    }


@router.get("/runs")
def list_runs() -> list[dict]:
    return runs.list_runs()


@router.get("/result")
def result(run: Optional[str] = None, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    return _result(run, start, end)


@router.post("/fetch")
def fetch() -> dict:
    if jobs.running(TOOL):
        return jobs.running(TOOL).as_dict()
    return jobs.start(TOOL, tr("拉取 PFA.com 订单", "Pull PFA.com orders"), lambda j: service.pull(j.progress)).as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, tr("没有这个任务", "No such job"))
    return job.as_dict()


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
def export_xlsx(run: Optional[str] = None, start: Optional[date] = None, end: Optional[date] = None) -> Response:
    out = _result(run, start, end)
    name = tr("PFA.com订单", "PFA.com-orders") + f"_{out['range']['start']}_{out['range']['end']}.xlsx"
    return Response(
        export.workbook(out),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
