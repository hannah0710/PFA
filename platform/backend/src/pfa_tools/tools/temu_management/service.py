"""What the API and CLI call: sync the sheet, pull my168, compute for the pages."""

from datetime import date, timedelta
from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management import sheet, source, specs, store
from pfa_tools.tools.temu_management.compute import compute


def sync_sheet() -> dict:
    """Read the Google Sheet and make the stored catalog match it."""
    s = settings_mod.load()
    wb = sheet.fetch(s.sheet_url, s.summary_gid, s.listing_gid, s.images_gid or None)
    warnings = [tr(f"图片没读到：{wb.image_error}", f"Pictures not read: {wb.image_error}")] if wb.image_error else []
    out = store.sync_catalog(wb, warnings)
    if s.specs_on:
        try:
            out["specs"] = sync_specs()
        except specs.SpecsError as exc:
            out["warnings"].append(tr(f"尺寸重量没有和表格同步：{exc}", f"Sizes and weights not synced with the sheet: {exc}"))
    return out


def _by() -> str:
    return settings_mod.load().user_name.strip() or "tool"


def sync_specs() -> dict:
    """Write listings edited here but not yet in the sheet, then read the
    sheet's Listing Specs back (the sheet wins)."""
    s = settings_mod.load()
    with specs.Client(s.specs_url, s.specs_token) as client:
        dirty = [l for l in store.listings() if l["in_sheet"] and l["spec_dirty"]]
        if dirty:
            client.push([specs.row(l, _by()) for l in dirty])
            store.mark_synced([l["id"] for l in dirty])
        applied = store.apply_specs(client.fetch())
    return {"pushed": len(dirty), **applied}


def push_all() -> dict:
    """Write every listing's size and weight to the sheet (the first setup)."""
    s = settings_mod.load()
    rows = [l for l in store.listings() if l["in_sheet"]]
    with specs.Client(s.specs_url, s.specs_token) as client:
        out = client.push([specs.row(l, _by()) for l in rows])
    store.mark_synced([l["id"] for l in rows])
    return {"written": out.get("written", len(rows))}


def after_edit(listing: dict, changes: list[tuple]) -> str:
    """Write one page edit to the sheet. 'synced', 'pending' (kept for the next
    sync), or 'off' (sheet sync not set up)."""
    s = settings_mod.load()
    if not changes:
        return "synced" if not listing.get("spec_dirty") else "pending"
    if not s.specs_on:
        return "off"
    at = specs.now()
    try:
        with specs.Client(s.specs_url, s.specs_token, timeout=20.0) as client:
            client.push([specs.row(listing, _by(), at)], specs.log_rows(listing, changes, _by(), at))
    except (specs.SpecsError, Exception):
        return "pending"
    store.mark_synced([listing["id"]])
    return "synced"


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
