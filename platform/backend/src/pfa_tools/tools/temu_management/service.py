"""What the API and CLI call: pull and save, compute for the pages."""

from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management import settings as settings_mod
from pfa_tools.tools.temu_management import source, store
from pfa_tools.tools.temu_management.compute import compute


def pull(progress: Optional[source.Progress] = None) -> dict:
    """Log in if needed, read every catalog SKU's stock, save it as a new pull."""
    settings = settings_mod.load()
    skus = [p["sku"] for p in store.products()]
    raw = source.fetch(skus, settings.concurrency, progress)
    warnings = []
    if raw["missing"]:
        warnings.append(tr(f"报表里找不到 {len(raw['missing'])} 个 SKU：{', '.join(raw['missing'])}",
                           f"{len(raw['missing'])} SKUs not in the report: {', '.join(raw['missing'])}"))
    pull_id = store.save_pull(raw["stock"], raw["sales"], raw["requests"], len(skus), raw["found"], warnings)
    return {"pull": pull_id, "found": raw["found"], "skus": len(skus)}


def result(pull_id: Optional[int] = None) -> dict:
    return compute(store.pull(pull_id), store.products(), store.listings(), settings_mod.load())
