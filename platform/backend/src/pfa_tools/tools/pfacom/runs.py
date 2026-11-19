"""Saved pulls: one folder per pull.

    ~/.pfa-tools/pfacom/runs/<YYYYmmdd-HHMMSS>/
        snapshot.json   normalized (models.Snapshot) — what the pages read
        raw.json        the API responses as received
"""

import json
import re
from pathlib import Path
from typing import Optional

from pfa_tools.core.config import tool_dir
from pfa_tools.tools.pfacom.models import Snapshot

_ID = re.compile(r"^\d{8}-\d{6}$")


def _root() -> Path:
    return tool_dir("pfacom") / "runs"


def save(snapshot: Snapshot, raw: Optional[dict] = None) -> str:
    run_id = snapshot.pulled_at.strftime("%Y%m%d-%H%M%S")
    folder = _root() / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "snapshot.json").write_text(snapshot.model_dump_json(), encoding="utf-8")
    if raw is not None:
        (folder / "raw.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return run_id


def load(run_id: str) -> Snapshot:
    path = _root() / run_id / "snapshot.json"
    if not _ID.match(run_id) or not path.exists():
        raise FileNotFoundError(run_id)
    return Snapshot.model_validate_json(path.read_text(encoding="utf-8"))


def list_runs() -> list[dict]:
    """Newest first: [{id, pulled_at, orders}]."""
    out = []
    root = _root()
    if not root.exists():
        return out
    for path in root.glob("*/snapshot.json"):
        try:
            head = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({"id": path.parent.name, "pulled_at": head.get("pulled_at"),
                    "orders": len(head.get("orders") or [])})
    out.sort(key=lambda r: r["pulled_at"] or "", reverse=True)
    return out


def latest() -> Optional[str]:
    runs = list_runs()
    return runs[0]["id"] if runs else None


def latest_wms() -> list[dict]:
    """The outbound orders of the newest pull that has any."""
    for run in list_runs():
        wms = (load_raw(run["id"]) or {}).get("wms")
        if wms:
            return wms
    return []


def load_raw(run_id: Optional[str]) -> Optional[dict]:
    """A saved pull's raw responses (None if there's none) — the next pull
    reuses the change logs of orders already closed."""
    if not run_id or not _ID.match(run_id):
        return None
    path = _root() / run_id / "raw.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
