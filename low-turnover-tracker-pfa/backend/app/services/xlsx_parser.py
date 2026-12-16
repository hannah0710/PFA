"""Parse 产品库存信息.xlsx.

The file has ONE sheet ('Sheet2'), data rows 2..543. Only these are used:
  - column 2  -> SKU (str, stripped)
  - column 10 -> 原产地 / origin country (display only)
  - embedded images -> per-SKU product photo
Stock and cost columns in the xlsx are ignored (unreliable manual count; cost
comes from the cost API).
"""

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET

import openpyxl

SHEET_NAME = "Sheet2"
FIRST_DATA_ROW = 2
COL_SKU = 2
COL_ORIGIN = 10

_NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


@dataclass
class SkuRecord:
    sku: str
    origin_country: Optional[str] = None


def _iter_data_rows(ws):
    for row in range(FIRST_DATA_ROW, ws.max_row + 1):
        raw = ws.cell(row=row, column=COL_SKU).value
        if raw is None:
            continue
        sku = str(raw).strip()
        if not sku:
            continue
        origin = ws.cell(row=row, column=COL_ORIGIN).value
        origin = str(origin).strip() if origin not in (None, "") else None
        yield row, sku, origin


def parse_xlsx(xlsx_path: Path) -> list[SkuRecord]:
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True, read_only=True)
    try:
        ws = wb[SHEET_NAME]
        out: list[SkuRecord] = []
        seen: set[str] = set()
        for _row, sku, origin in _iter_data_rows(ws):
            if sku in seen:
                continue
            seen.add(sku)
            out.append(SkuRecord(sku=sku, origin_country=origin))
        return out
    finally:
        wb.close()


def get_tracked_skus(xlsx_path: Path) -> list[str]:
    """Canonical roster: the SKU column of the source xlsx, in file order.

    The warehouse refresh queries exactly this list every run — never the DB.
    Add a row to the xlsx to start tracking a new SKU.
    """
    return [r.sku for r in parse_xlsx(xlsx_path)]


def _row_to_image(xlsx_path: Path) -> dict[int, str]:
    """Map 1-based worksheet row -> 'xl/media/imageN.jpeg' via drawing1.xml."""
    row_img: dict[int, str] = {}
    with zipfile.ZipFile(xlsx_path) as zf:
        names = set(zf.namelist())
        drawing = "xl/drawings/drawing1.xml"
        rels = "xl/drawings/_rels/drawing1.xml.rels"
        if drawing not in names or rels not in names:
            return row_img
        rid_to_target: dict[str, str] = {}
        for rel in ET.fromstring(zf.read(rels)):
            rid = rel.get("Id", "")
            target = rel.get("Target", "")
            # e.g. "../media/image1.jpeg" -> "xl/media/image1.jpeg"
            target = target.replace("../", "xl/")
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")
            rid_to_target[rid] = target
        root = ET.fromstring(zf.read(drawing))
        for anchor in root.findall(".//xdr:twoCellAnchor", _NS) + root.findall(
            ".//xdr:oneCellAnchor", _NS
        ):
            frm = anchor.find("xdr:from", _NS)
            if frm is None:
                continue
            row_el = frm.find("xdr:row", _NS)
            blip = anchor.find(".//a:blip", _NS)
            if row_el is None or blip is None:
                continue
            embed = blip.get(f"{{{_NS['r']}}}embed")
            target = rid_to_target.get(embed)
            if target and target in names:
                row_img[int(row_el.text) + 1] = target
    return row_img


def map_images_to_skus(xlsx_path: Path, output_dir: Path) -> dict[str, str]:
    """Extract each product image to output_dir; return {sku: filename}."""
    row_img = _row_to_image(xlsx_path)
    if not row_img:
        return {}
    output_dir.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True, read_only=True)
    sku_to_file: dict[str, str] = {}
    try:
        ws = wb[SHEET_NAME]
        row_sku = {row: sku for row, sku, _ in _iter_data_rows(ws)}
    finally:
        wb.close()
    with zipfile.ZipFile(xlsx_path) as zf:
        for row, target in row_img.items():
            sku = row_sku.get(row)
            if not sku:
                continue
            ext = Path(target).suffix or ".jpeg"
            filename = f"{_safe(sku)}{ext}"
            (output_dir / filename).write_bytes(zf.read(target))
            sku_to_file[sku] = filename
    return sku_to_file


def _safe(sku: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in sku)
