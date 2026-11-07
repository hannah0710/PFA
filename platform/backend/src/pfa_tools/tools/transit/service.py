"""What the API and CLI call: pull, compute a saved pull."""

from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.tools.transit import history, runs
from pfa_tools.tools.transit import settings as settings_mod
from pfa_tools.tools.transit.compute import compute
from pfa_tools.tools.transit.moves import build_moves
from pfa_tools.tools.transit.settings import Settings
from pfa_tools.tools.transit.sources import live


def pull(progress: Optional[live.Progress] = None, settings: Optional[Settings] = None) -> str:
    """Log in if needed, pull, save. Returns the run id."""
    settings = settings or settings_mod.load()
    progress = progress or live._noop
    progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    past = history.load()  # before this pull is added
    try:
        with PfaClient(token, concurrency=settings.concurrency) as client:
            raw = live.fetch(client, settings, progress=progress, past=past)
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新拉取（会再弹出登录窗口）。", "The login expired; pull again (the login window opens again).")) from exc
        raise
    snapshot = live.build(raw)
    snapshot.moves = build_moves(snapshot, past, settings)
    run_id = runs.save(snapshot, raw)
    history.record(past, snapshot, run_id)
    return run_id


def result(run_id: str, settings: Optional[Settings] = None) -> dict:
    out = compute(runs.load(run_id), settings or settings_mod.load())
    out["run"]["id"] = run_id
    return out
