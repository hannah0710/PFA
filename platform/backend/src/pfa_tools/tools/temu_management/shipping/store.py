"""Batches on disk: ~/.pfa-tools/temu/batches/<id>/ with batch.json and the
files uploaded for it (the order export, the label PDF)."""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from pfa_tools.core.config import tool_dir
from pfa_tools.tools.temu_management.shipping.models import Batch


def _root() -> Path:
    path = tool_dir("temu_management") / "batches"
    path.mkdir(parents=True, exist_ok=True)
    return path


def folder(batch_id: str) -> Path:
    if not batch_id or "/" in batch_id or ".." in batch_id:
        raise FileNotFoundError(batch_id)
    return _root() / batch_id


def new_id() -> str:
    base = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate, n = base, 1
    while (_root() / candidate).exists():
        n += 1
        candidate = f"{base}-{n}"
    return candidate


def save(batch: Batch) -> None:
    path = folder(batch.id)
    path.mkdir(parents=True, exist_ok=True)
    (path / "batch.json").write_text(batch.model_dump_json(indent=1), encoding="utf-8")


def load(batch_id: str) -> Batch:
    path = folder(batch_id) / "batch.json"
    if not path.exists():
        raise FileNotFoundError(batch_id)
    return Batch.model_validate_json(path.read_text(encoding="utf-8"))


def save_file(batch_id: str, name: str, data: bytes) -> None:
    (folder(batch_id) / name).write_bytes(data)


def read_file(batch_id: str, name: str) -> bytes:
    return (folder(batch_id) / name).read_bytes()


def list_batches() -> list[dict]:
    out = []
    for path in sorted(_root().iterdir(), reverse=True):
        f = path / "batch.json"
        if not f.exists():
            continue
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        orders = [o for o in raw.get("orders") or [] if not o.get("skip")]
        out.append({
            "id": raw["id"], "created_at": raw.get("created_at", ""), "report_name": raw.get("report_name", ""),
            "orders": len(orders),
            "confirmed": sum(1 for o in orders if o.get("confirmed")),
        })
    return out


def latest() -> Optional[str]:
    items = list_batches()
    return items[0]["id"] if items else None
