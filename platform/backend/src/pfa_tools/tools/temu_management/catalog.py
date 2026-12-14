"""Reading the Temu selection workbook (Temu选品.xlsx).

- **Summary**: one row per product; `ITEM NO.` is the wholesale (ERP) number,
  the same as the restock report's per-warehouse `number`. The retail SKU the
  report lists is usually `<ITEM NO.>-A`.
- **Listing**: one row per Temu listing. `#` numbers them; `ITEM NO.` is one
  SKU (a same-SKU pack, `Pack` units of it) or several joined with `+`
  (a mix set), each optionally `*n`.

Headers are matched by name (trimmed, any case), not by column position.
"""

import io
import math
import re
from dataclasses import dataclass, field
from typing import Optional

import openpyxl


@dataclass
class Product:
    sku: str
    name: str = ""
    brand: str = ""
    batch: Optional[int] = None
    pack: str = ""


@dataclass
class Component:
    sku: str
    units: int


@dataclass
class Listing:
    listing_no: int
    name: str
    item_no: str
    temu_sku_id: str = ""
    batch: Optional[int] = None
    brand: str = ""
    pack: Optional[int] = None
    type: str = ""
    components: list[Component] = field(default_factory=list)
    #: The components' units don't add up to the pack (shown, not guessed).
    warning: str = ""


@dataclass
class Workbook:
    products: list[Product]
    listings: list[Listing]


class CatalogError(ValueError):
    pass


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _header(ws, wanted: dict[str, tuple[str, ...]]) -> tuple[int, dict[str, int]]:
    """(header row number, {key: column index}) — the first row within the
    top 10 that has every key's header."""
    for row_no, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
        names = [_norm(v) for v in row]
        cols: dict[str, int] = {}
        for key, options in wanted.items():
            for i, name in enumerate(names):
                if name in options:
                    cols[key] = i
                    break
        if "sku" in cols and len(cols) >= 2:
            return row_no, cols
    raise CatalogError(f"{ws.title}: header row not found")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _int(value) -> Optional[int]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return int(f) if math.isfinite(f) else None


def _cell(row, cols, key):
    i = cols.get(key)
    return row[i] if i is not None and i < len(row) else None


_PART = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9.\-_/]*)\s*(?:\*\s*(\d+))?\s*$")


def components(item_no: str, pack: Optional[int]) -> tuple[list[Component], str]:
    """'A+B+C' / 'A*2 + B*2' / 'A' with its pack → the units of each SKU.

    One SKU: `pack` units of it. Several: each part's own `*n` (1 if none).
    When those don't add up to the pack but the pack splits evenly over the
    parts ('W + R + L + K*2' with pack 8 → 2 each), the even split is used.
    """
    parts = [p for p in re.split(r"\+", item_no or "") if p.strip()]
    parsed: list[Component] = []
    for part in parts:
        m = _PART.match(part)
        if not m:
            return [], f"cannot read '{part.strip()}'"
        parsed.append(Component(m.group(1).upper(), int(m.group(2) or 1)))
    if not parsed:
        return [], "no SKU"
    if len(parsed) == 1:
        sku = parsed[0]
        units = pack or sku.units
        return [Component(sku.sku, units)], ""
    total = sum(c.units for c in parsed)
    if pack and total != pack:
        if pack % len(parsed) == 0:
            return [Component(c.sku, pack // len(parsed)) for c in parsed], ""
        return parsed, f"units add up to {total}, pack is {pack}"
    return parsed, ""


SUMMARY_COLS = {
    "batch": ("batch",),
    "sku": ("item no.", "item no", "sku"),
    "name": ("product desprition", "product description", "description"),
    "brand": ("brand",),
    "pack": ("pack",),
}

LISTING_COLS = {
    "batch": ("batch",),
    "no": ("#",),
    "temu": ("temu sku id",),
    "name": ("listing",),
    "sku": ("item no.", "item no"),
    "brand": ("brand",),
    "pack": ("pack",),
    "type": ("type",),
}


def read(data: bytes) -> Workbook:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:  # not an xlsx
        raise CatalogError(f"not an Excel workbook: {exc}") from exc
    sheets = {_norm(ws.title): ws for ws in wb.worksheets}
    if "summary" not in sheets or "listing" not in sheets:
        raise CatalogError("the workbook needs a 'Summary' and a 'Listing' sheet")

    products: list[Product] = []
    seen: set[str] = set()
    ws = sheets["summary"]
    head, cols = _header(ws, SUMMARY_COLS)
    for row in ws.iter_rows(min_row=head + 1, values_only=True):
        sku = _text(_cell(row, cols, "sku")).upper()
        if not sku or sku in seen or sku.startswith("#"):
            continue
        seen.add(sku)
        products.append(Product(
            sku=sku, name=_text(_cell(row, cols, "name")), brand=_text(_cell(row, cols, "brand")).replace("#N/A", ""),
            batch=_int(_cell(row, cols, "batch")), pack=_text(_cell(row, cols, "pack")),
        ))

    listings: list[Listing] = []
    ws = sheets["listing"]
    head, cols = _header(ws, LISTING_COLS)
    last_batch: Optional[int] = None
    numbers: set[int] = set()
    for row in ws.iter_rows(min_row=head + 1, values_only=True):
        name = _text(_cell(row, cols, "name"))
        item_no = _text(_cell(row, cols, "sku"))
        if not name and not item_no:
            continue
        batch = _int(_cell(row, cols, "batch"))
        last_batch = batch if batch is not None else last_batch
        no = _int(_cell(row, cols, "no"))
        if no is None or no in numbers:
            no = max(numbers, default=0) + 1
        numbers.add(no)
        pack = _int(_cell(row, cols, "pack"))
        comps, warning = components(item_no, pack)
        listings.append(Listing(
            listing_no=no, name=name, item_no=item_no, temu_sku_id=_text(_cell(row, cols, "temu")),
            batch=last_batch, brand=_text(_cell(row, cols, "brand")), pack=pack,
            type=_text(_cell(row, cols, "type")), components=comps, warning=warning,
        ))
        # A listing's SKUs belong to the catalog even if Summary missed them.
        for c in comps:
            if c.sku not in seen:
                seen.add(c.sku)
                products.append(Product(sku=c.sku, brand=_text(_cell(row, cols, "brand"))))
    return Workbook(products, listings)
