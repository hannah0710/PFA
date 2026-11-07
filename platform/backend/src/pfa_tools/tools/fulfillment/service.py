"""What the API and CLI call: pull a warehouse, compute a saved pull."""

from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.core.jobs import Job
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.tools.fulfillment import arrived, runs
from pfa_tools.tools.fulfillment import settings as settings_mod
from pfa_tools.tools.fulfillment.compute import compute
from pfa_tools.tools.fulfillment.settings import Settings
from pfa_tools.tools.fulfillment.sources import live


def pull(warehouse: str, job: Optional[Job] = None, settings: Optional[Settings] = None) -> str:
    """Log in if needed, pull, save. Returns the run id."""
    settings = settings or settings_mod.load()
    progress = job.progress if job else (lambda *a, **k: None)
    progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    horizon = max(settings.window_days, 30)
    try:
        with PfaClient(token, concurrency=settings.concurrency) as client:
            raw = live.fetch(
                client, warehouse, horizon_days=horizon, progress=progress,
                wait_audit_overdue_days=settings.wait_audit_max_overdue_days if settings.include_wait_audit else None,
                transit_eta_days=settings.eta_grace_days,
            )
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新拉取（会再弹出登录窗口）。", "The login expired; pull again (the login window opens again).")) from exc
        raise
    snapshot = live.build(raw)
    return runs.save(snapshot, raw)


def result(
    run_id: str,
    settings: Optional[Settings] = None,
    window_days: Optional[int] = None,
    sort: Optional[str] = None,
) -> dict:
    settings = settings or settings_mod.load()
    if sort:
        settings = settings.model_copy(update={"pickup_sort": sort})
    snapshot = runs.load(run_id)
    previous_id = runs.previous(run_id)
    previous = runs.load(previous_id) if previous_id else None
    out = compute(
        snapshot, settings, arrived.load_text(snapshot.warehouse),
        window_days=window_days, previous=previous,
    )
    out["run"]["id"] = run_id
    return out
