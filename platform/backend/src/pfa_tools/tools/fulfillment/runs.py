"""Saved pulls: one folder per pull, per warehouse.

    ~/.pfa-tools/fulfillment/runs/<warehouse>/<YYYYmmdd-HHMMSS>/
        snapshot.json   normalized (models.Snapshot) — what the pages read
        raw.json        the API responses as received (live pulls only)
"""

import json
import re
from pathlib import Path
from typing import Optional

from pfa_tools.core.config import tool_dir
from pfa_tools.tools.fulfillment.models import Snapshot


def _root() -> Path:
    return tool_dir("fulfillment") / "runs"


def safe(warehouse: str) -> str:
    return re.sub(r"[^\w.-]+", "_", warehouse).strip("_")


def save(snapshot: Snapshot, raw: Optional[dict] = None) -> str:
    stamp = snapshot.pulled_at.strftime("%Y%m%d-%H%M%S")
    run_id = f"{safe(snapshot.warehouse)}/{stamp}"
    folder = _root() / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "snapshot.json").write_text(snapshot.model_dump_json(), encoding="utf-8")
    if raw is not None:
        (folder / "raw.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return run_id


def load(run_id: str) -> Snapshot:
    path = _root() / run_id / "snapshot.json"
    if ".." in run_id or not path.exists():
        raise FileNotFoundError(run_id)
    return Snapshot.model_validate_json(path.read_text(encoding="utf-8"))


def list_runs(warehouse: Optional[str] = None) -> list[dict]:
    """Newest first: [{id, warehouse, pulled_at, source, orders}]."""
    out = []
    root = _root()
    if not root.exists():
        return out
    for path in root.glob("*/*/snapshot.json"):
        run_id = f"{path.parent.parent.name}/{path.parent.name}"
        if warehouse and path.parent.parent.name != safe(warehouse):
            continue
        try:
            head = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({
            "id": run_id, "warehouse": head.get("warehouse"), "pulled_at": head.get("pulled_at"),
            "source": head.get("source"), "orders": len(head.get("orders") or []),
        })
    out.sort(key=lambda r: r["pulled_at"] or "", reverse=True)
    return out


def latest(warehouse: Optional[str] = None) -> Optional[str]:
    runs = list_runs(warehouse)
    return runs[0]["id"] if runs else None


def previous(run_id: str) -> Optional[str]:
    """The pull of the same warehouse just before this one."""
    warehouse = run_id.split("/", 1)[0]
    ids = [r["id"] for r in list_runs() if r["id"].split("/", 1)[0] == warehouse]
    if run_id in ids:
        i = ids.index(run_id)
        return ids[i + 1] if i + 1 < len(ids) else None
    return None
