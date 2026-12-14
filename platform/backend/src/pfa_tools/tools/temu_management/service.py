"""What the API and CLI call: sync the sheet, pull my168, compute for the pages."""

from datetime import date, timedelta
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management import sheet, source, store
from pfa_tools.tools.temu_management.compute import compute


def sync_sheet() -> dict:
    """Read the Google Sheet and make the stored catalog match it."""
    s = settings_mod.load()
    wb = sheet.fetch(s.sheet_url, s.summary_gid, s.listing_gid, s.images_gid or None)
    warnings = [tr(f"图片没读到：{wb.image_error}", f"Pictures not read: {wb.image_error}")] if wb.image_error else []
    return store.sync_catalog(wb, warnings)


def pull(progress: Optional[source.Progress] = None) -> dict:
    """The whole refresh: the sheet first (no login), then my168."""
    progress = progress or source._noop
    s = settings_mod.load()
    progress(tr("读取 Google 表格", "Reading the Google Sheet"))
    synced = sync_sheet()
    pulled = source.fetch(s.order_days, s.concurrency, progress)
    return {"sheet": synced, **pulled}


def result(pull_id: Optional[int] = None) -> dict:
    s = settings_mod.load()
    since = (date.today() - timedelta(days=31)).isoformat()
    out = compute(store.pull(pull_id), store.products(), store.listings(), store.orders(since), s)
    out["sync"] = store.last_sync()
    return out


def orders(days: int = 30) -> list[dict]:
    return store.orders((date.today() - timedelta(days=days)).isoformat())
