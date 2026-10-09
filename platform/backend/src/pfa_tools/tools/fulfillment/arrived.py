"""Which containers count as arrived (at port, or at the warehouse unloaded).

The system can't tell: a container shows "in transit" until it's received.
So:

* default — every container whose ETA has passed counts as arrived;
* a pasted list, when there is one, decides instead: only the containers on
  it count. One per line, by container number (CSGU6408156) or loading order
  (2026United-155 / United-155 / 2026年MT-171 / 26MT-171), optionally with a
  date — the way the arrived-container sheets are copied out of Excel:

      CSGU6408156    2026-09-24 00:00:00
      CCLU7785520    到港日期:2026-9-29
      United-161     10/3
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from pfa_tools.core.config import tool_dir

_CONTAINER = re.compile(r"\b([A-Z]{4}\d{7})\b")
_LOADING = re.compile(r"(?<![A-Z0-9])((?:20)?\d{2}\s*年?\s*)?([A-Z][A-Z]*)\s*-\s*(\d+)\b")
_DATE_YMD = re.compile(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")
_DATE_MD = re.compile(r"(?<![\d-])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d-])")


def loading_key(text: str) -> str:
    """'2026United-155', 'United-155', '2026年MT-171', '26MT-171' → 'UNITED-155' / 'MT-171'."""
    m = _LOADING.search(str(text or "").upper())
    return f"{m.group(2)}-{int(m.group(3))}" if m else ""


@dataclass
class Entry:
    line_no: int
    text: str
    container: str = ""
    loading: str = ""  # loading_key form
    on: Optional[date] = None


@dataclass
class ArrivedList:
    entries: list[Entry] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.entries)

    def find(self, container: str, loading_order: str) -> Optional[Entry]:
        key = loading_key(loading_order)
        for e in self.entries:
            if (container and e.container == container.upper()) or (key and e.loading == key):
                return e
        return None


def _date(text: str, year: int) -> Optional[date]:
    m = _DATE_YMD.search(text)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = _DATE_MD.search(text)
        if m:
            y = m.group(3)
            y = year if not y else int(y) + (2000 if len(y) == 2 else 0)
            return date(y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    return None


def parse(text: str, year: Optional[int] = None) -> ArrivedList:
    year = year or date.today().year
    out = ArrivedList()
    for no, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        upper = line.upper()
        container = _CONTAINER.search(upper)
        # A loading order inside the date text ("2026-09-24") isn't one —
        # look for it with the dates blanked out.
        loading = loading_key(_DATE_YMD.sub(" ", upper))
        if not container and not loading:
            out.errors.append((no, raw))
            continue
        out.entries.append(Entry(
            line_no=no, text=raw,
            container=container.group(1) if container else "",
            loading=loading,
            on=_date(line, year),
        ))
    return out


# --- the saved list (one per warehouse) ---------------------------------------


def _path(warehouse: str):
    safe = re.sub(r"[^\w.-]+", "_", warehouse)
    return tool_dir("fulfillment") / "arrived" / f"{safe}.txt"


def load_text(warehouse: str) -> str:
    path = _path(warehouse)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def save_text(warehouse: str, text: str) -> None:
    """Saves the list, and a dated copy so a past day can be looked up."""
    path = _path(warehouse)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    history = path.parent / "history"
    history.mkdir(exist_ok=True)
    (history / f"{path.stem}_{date.today().isoformat()}.txt").write_text(text, encoding="utf-8")
