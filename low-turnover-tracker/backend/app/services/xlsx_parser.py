"""Parse the low-turnover stock xlsx file.

Handles all data quirks documented in IMPLEMENTATION_PLAN.md:
- "/" string → None
- Formula cells returning None (merged rows 88-116) → compute manually
- Sheet 2 is canonical for overlapping SKUs
- Image extraction from drawing XML
"""

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET

import openpyxl

SHEET1_NAME = "Brooklyn Office Low Turnover "
SHEET2_NAME = "United Scents(includ Brooklyn)"

# Column indices (1-based for openpyxl)
COL_SKU = 2
COL_US_STOCK = 4
COL_US_COST = 5
COL_US_VALUE = 6
COL_CN_STOCK = 7
COL_CN_COST = 8
COL_CN_VALUE = 9


@dataclass
class SkuRecord:
    sku: str
    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None
    is_brooklyn: bool = False


def _clean_value(val) -> Optional[float]:
    """Convert cell value, treating '/' as None."""
    if val is None or val == "/":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _clean_int(val) -> Optional[int]:
    """Convert cell value to int, treating '/' as None."""
    if val is None or val == "/":
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _parse_sheet(ws, start_row: int, end_row: int) -> dict[str, SkuRecord]:
    """Parse a worksheet into a dict of SKU -> SkuRecord."""
    records: dict[str, SkuRecord] = {}
    for row_num in range(start_row, end_row + 1):
        sku_val = ws.cell(row=row_num, column=COL_SKU).value
        if sku_val is None:
            continue
        sku = str(sku_val).strip()
        if not sku:
            continue

        us_stock = _clean_int(ws.cell(row=row_num, column=COL_US_STOCK).value)
        us_cost = _clean_value(ws.cell(row=row_num, column=COL_US_COST).value)
        us_value = _clean_value(ws.cell(row=row_num, column=COL_US_VALUE).value)
        cn_stock = _clean_int(ws.cell(row=row_num, column=COL_CN_STOCK).value)
        cn_cost = _clean_value(ws.cell(row=row_num, column=COL_CN_COST).value)
        cn_value = _clean_value(ws.cell(row=row_num, column=COL_CN_VALUE).value)

        # Compute value manually if formula returned None but stock+cost available
        if us_value is None and us_stock is not None and us_cost is not None:
            us_value = round(us_stock * us_cost, 2)
        if cn_value is None and cn_stock is not None and cn_cost is not None:
            cn_value = round(cn_stock * cn_cost, 2)

        records[sku] = SkuRecord(
            sku=sku,
            us_stock=us_stock,
            us_landing_cost=us_cost,
            us_stock_value=us_value,
            china_stock=cn_stock,
            china_fob_cost=cn_cost,
            china_stock_value=cn_value,
        )
    return records


def parse_xlsx(xlsx_path: Path) -> list[SkuRecord]:
    """Parse xlsx and return deduplicated list of SkuRecords.

    Sheet 2 is canonical for overlapping SKUs.
    Brooklyn sheet marks is_brooklyn=True.
    """
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True)

    # Parse Sheet 1 (Brooklyn): rows 2-51
    ws1 = wb[SHEET1_NAME]
    brooklyn_records = _parse_sheet(ws1, 2, 51)
    brooklyn_skus = set(brooklyn_records.keys())

    # Parse Sheet 2 (United Scents): rows 2-116
    ws2 = wb[SHEET2_NAME]
    us_records = _parse_sheet(ws2, 2, 116)

    wb.close()

    # Merge: Sheet 2 is canonical. All SKUs come from Sheet 2 now
    # (all Brooklyn SKUs were merged into it).
    final: list[SkuRecord] = []
    for sku, rec in us_records.items():
        rec.is_brooklyn = sku in brooklyn_skus
        final.append(rec)

    return final


def get_tracked_skus(xlsx_path: Path) -> dict[str, bool]:
    """Canonical SKU roster: {sku: is_brooklyn}, read straight from the source xlsx.

    This is the source of truth for "which SKUs do we track" — the warehouse
    API refresh queries exactly this list on every run, never the DB's Product
    table. To track a new SKU, add a row to the xlsx; it's picked up on the
    next refresh with no other change needed.
    """
    return {rec.sku: rec.is_brooklyn for rec in parse_xlsx(xlsx_path)}


def extract_images(xlsx_path: Path, output_dir: Path) -> dict[int, str]:
    """Extract product images from xlsx and map to row numbers.

    Returns dict of {row_number: filename} for Sheet 2.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    row_to_file: dict[int, str] = {}

    with zipfile.ZipFile(xlsx_path, "r") as zf:
        # Find drawing XML files
        drawing_files = [n for n in zf.namelist() if n.startswith("xl/drawings/drawing") and n.endswith(".xml")]

        # Find the drawing for Sheet 2 via rels
        sheet2_drawing = None
        rels_files = [n for n in zf.namelist() if "sheet2.xml.rels" in n.lower() or "sheet3.xml.rels" in n.lower()]

        # Try to find which drawing corresponds to which sheet via _rels
        for rels_path in zf.namelist():
            if not rels_path.endswith(".rels") or "worksheets" not in rels_path:
                continue
            rels_xml = zf.read(rels_path).decode("utf-8")
            # Check if this rels file references a drawing
            if "drawing" in rels_xml.lower():
                # Determine sheet number from filename
                sheet_match = re.search(r"sheet(\d+)", rels_path)
                if sheet_match:
                    sheet_num = int(sheet_match.group(1))
                    drawing_match = re.search(r'Target="[^"]*?(drawing\d+\.xml)', rels_xml)
                    if drawing_match and sheet_num == 2:
                        sheet2_drawing = f"xl/drawings/{drawing_match.group(1)}"

        if not sheet2_drawing and drawing_files:
            # Fallback: if there are 2 drawings, sheet2 likely uses drawing2
            if len(drawing_files) >= 2:
                sheet2_drawing = drawing_files[1]
            else:
                sheet2_drawing = drawing_files[0]

        if not sheet2_drawing or sheet2_drawing not in zf.namelist():
            return row_to_file

        # Parse drawing XML to map images to rows
        drawing_xml = zf.read(sheet2_drawing).decode("utf-8")
        root = ET.fromstring(drawing_xml)

        # Namespace handling
        ns = {
            "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
            "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        }

        # Get drawing rels for image references
        drawing_rels_path = sheet2_drawing.replace("xl/drawings/", "xl/drawings/_rels/") + ".rels"
        rId_to_image: dict[str, str] = {}
        if drawing_rels_path in zf.namelist():
            rels_xml = zf.read(drawing_rels_path).decode("utf-8")
            rels_root = ET.fromstring(rels_xml)
            for rel in rels_root:
                rid = rel.get("Id", "")
                target = rel.get("Target", "")
                if "image" in target.lower() or "media" in target.lower():
                    # Normalize path
                    if target.startswith(".."):
                        target = "xl/" + target.lstrip("../")
                    elif not target.startswith("xl/"):
                        target = "xl/drawings/" + target
                    rId_to_image[rid] = target

        # Parse twoCellAnchor elements
        for anchor in root.findall(".//xdr:twoCellAnchor", ns):
            from_elem = anchor.find("xdr:from", ns)
            if from_elem is None:
                continue
            row_elem = from_elem.find("xdr:row", ns)
            if row_elem is None:
                continue
            row_idx = int(row_elem.text)  # 0-based
            row_num = row_idx + 1  # Convert to 1-based

            # Find the image reference
            pic = anchor.find(".//xdr:pic", ns)
            if pic is None:
                continue
            blip_fill = pic.find(".//xdr:blipFill", ns)
            if blip_fill is None:
                continue
            blip = blip_fill.find(".//a:blip", ns)
            if blip is None:
                continue
            r_embed = blip.get(f"{{{ns['r']}}}embed", "")
            if r_embed not in rId_to_image:
                continue

            image_path = rId_to_image[r_embed]
            if image_path not in zf.namelist():
                continue

            # Extract image
            ext = Path(image_path).suffix or ".png"
            filename = f"row_{row_num}{ext}"
            img_data = zf.read(image_path)
            (output_dir / filename).write_bytes(img_data)
            row_to_file[row_num] = filename

    return row_to_file


def map_images_to_skus(
    xlsx_path: Path, output_dir: Path
) -> dict[str, str]:
    """Extract images and map them to SKU strings.

    Returns dict of {sku: image_filename}.
    """
    row_images = extract_images(xlsx_path, output_dir)
    if not row_images:
        return {}

    # Read SKU values from Sheet 2 to map row numbers to SKUs
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True)
    ws = wb[SHEET2_NAME]
    sku_images: dict[str, str] = {}
    for row_num, filename in row_images.items():
        sku_val = ws.cell(row=row_num, column=COL_SKU).value
        if sku_val:
            sku = str(sku_val).strip()
            sku_images[sku] = filename
    wb.close()
    return sku_images
