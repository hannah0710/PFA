"""Read an uploaded spreadsheet (xlsx or csv) into rows of {header: value}.

TEMU's order export puts a notice above the header row, so the header is found
by a column name it must contain rather than assumed to be the first row.
"""

import csv
import io
from typing import Any, Iterable, Optional


def _cells_xlsx(data: bytes, sheet: Optional[str]) -> list[list[Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.worksheets[0]
    # TEMU exports declare a wrong sheet size; read-only mode trusts it and
    # returns blank rows unless the size is recomputed.
    ws.reset_dimensions()
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _cells_csv(data: bytes) -> list[list[Any]]:
    text = data.decode("utf-8-sig", errors="replace")
    return [list(r) for r in csv.reader(io.StringIO(text))]


def cells(data: bytes, filename: str = "", sheet: Optional[str] = None) -> list[list[Any]]:
    if filename.lower().endswith(".csv") or not data[:2] == b"PK":
        return _cells_csv(data)
    return _cells_xlsx(data, sheet)


def norm(text: Any) -> str:
    """A header as a lookup key: lower case, single spaces."""
    return " ".join(str(text or "").replace("\n", " ").split()).lower()


def rows(grid: list[list[Any]], must_have: str) -> list[dict[str, Any]]:
    """Rows under the first row that has a cell equal to `must_have`, keyed by
    normalized header. Empty rows are dropped."""
    key = norm(must_have)
    for i, row in enumerate(grid):
        headers = [norm(c) for c in row]
        if key in headers:
            out = []
            for r in grid[i + 1:]:
                if not any(c not in (None, "") for c in r):
                    continue
                out.append({h: (r[j] if j < len(r) else None) for j, h in enumerate(headers) if h})
            return out
    raise ValueError(f"no header row with “{must_have}”")


def pick(row: dict[str, Any], *names: str, contains: Iterable[str] = ()) -> Any:
    """The first non-empty of the named columns, then of any column whose
    header contains one of `contains`."""
    for n in names:
        v = row.get(norm(n))
        if v not in (None, ""):
            return v
    for part in contains:
        for h, v in row.items():
            if norm(part) in h and v not in (None, ""):
                return v
    return None


def text(v: Any) -> str:
    """A cell as text; whole floats (15-digit ids read as numbers) lose '.0'."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def number(v: Any, default: float = 0.0) -> float:
    if v in (None, ""):
        return default
    try:
        return float(str(v).replace(",", "").replace("$", "").strip())
    except ValueError:
        return default
