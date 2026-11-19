"""What the API and CLI call: pull, compute a saved pull."""

from datetime import date
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.client import PfaApiError
from pfa_tools.tools.pfacom import runs
from pfa_tools.tools.pfacom import settings as settings_mod
from pfa_tools.tools.pfacom.compute import compute
from pfa_tools.tools.pfacom.settings import Settings
from pfa_tools.tools.pfacom.sources import live


def pull(progress: Optional[live.Progress] = None, settings: Optional[Settings] = None) -> str:
    """Log in if needed, pull, save. Returns the run id."""
    settings = settings or settings_mod.load()
    progress = progress or live._noop
    progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    previous = runs.load_raw(runs.latest())
    if previous is not None and not previous.get("wms"):
        # The last pull couldn't read the WMS: its details are in an older one.
        previous = {**previous, "wms": runs.latest_wms()}
    try:
        raw, token = live.fetch(token, settings.concurrency, previous, progress)
    except PfaApiError as exc:
        # The pull may have switched company, which retires the old token.
        tokens.forget()
        if exc.is_auth_error:
            raise RuntimeError(tr("登录已失效，请重新拉取（会再弹出登录窗口）。", "The login expired; pull again (the login window opens again).")) from exc
        raise
    except Exception:
        tokens.forget()
        raise
    if raw.get("ended_on_pfacom"):
        # Stuck there, where the WMS answers nothing: a new sign-in starts on the person's own company.
        tokens.forget()
    else:
        tokens.replace(token)
    return runs.save(live.build(raw), raw)


def result(run_id: str, start: Optional[date] = None, end: Optional[date] = None,
           settings: Optional[Settings] = None) -> dict:
    out = compute(runs.load(run_id), settings or settings_mod.load(), start, end)
    out["run"]["id"] = run_id
    return out
