"""Every pull of a day, kept — not just the last one.

A day's folder only ever holds the latest data (raw/, boss.txt): a second
pull, a 「刷新待审核订单」, a re-applied external list all overwrite it. So
before anything is overwritten, the copy about to go is archived, gzipped,
and every pull or change is logged:

    <date>/pulls.jsonl                       one line per pull / change
    <date>/history/<HHMMSS>-<kind>/<file>.gz the data it replaced

With the latest data still in raw/, every version of the day is recoverable:
the current one in raw/, each earlier one under history/.
"""

import gzip
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

LOG = "pulls.jsonl"

#: Kinds of entries, as shown on the 历史 page.
FULL = "全量拉取"
PENDING = "刷新待审核订单"
RELEASE_ORDERS = "查找释放订单"
BOSS = "外部需求"


def archive(day_dir: Path, kind: str, files: Iterable[Path]) -> Optional[str]:
    """Gzip copies of the files about to be overwritten (those that exist)
    into history/<time>-<kind>/. Returns that folder, relative to the day."""
    existing = [f for f in files if f.exists()]
    if not existing:
        return None
    stamp = datetime.now().strftime("%H%M%S")
    folder = day_dir / "history" / f"{stamp}-{kind}"
    n = 1
    while folder.exists():  # two archives in the same second
        n += 1
        folder = day_dir / "history" / f"{stamp}-{kind}-{n}"
    folder.mkdir(parents=True)
    for f in existing:
        with f.open("rb") as src, gzip.open(folder / f"{f.name}.gz", "wb") as dst:
            shutil.copyfileobj(src, dst)
    return str(folder.relative_to(day_dir))


def log(day_dir: Path, kind: str, **details) -> dict:
    """Append one entry to the day's pull log."""
    entry = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **details}
    day_dir.mkdir(parents=True, exist_ok=True)
    with (day_dir / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def entries(day_dir: Path) -> list[dict]:
    path = day_dir / LOG
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def raw_files(raw_dir: Path) -> list[Path]:
    """Everything a full pull writes (and so overwrites)."""
    return sorted(p for p in raw_dir.glob("*.json")) if raw_dir.exists() else []
