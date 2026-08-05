"""
Merge 29 Brooklyn-only SKUs into the United Scents sheet.

Strategy: Work at the zip/XML level to preserve all drawings, images, and formatting.
Only modify: xl/worksheets/sheet2.xml, xl/drawings/drawing2.xml, drawing2.xml.rels

Source: Brooklyn+Office+Low-moving+Stock+0729.xlsx
Output: Brooklyn+Office+Low-moving+Stock+0729_updated.xlsx
"""

import os
import shutil
import zipfile
import tempfile
import re
from openpyxl import load_workbook

# ── Paths ──────────────────────────────────────────────────────────────────────
SRC = "/Users/hyang/documents/pfa/low_turnover/Brooklyn+Office+Low-moving+Stock+0729.xlsx"
DST = "/Users/hyang/documents/pfa/low_turnover/Brooklyn+Office+Low-moving+Stock+0729_updated.xlsx"

# ── Step 1: Read data using openpyxl (data_only) ─────────────────────────────
print("Step 1: Identifying Brooklyn-only SKUs...")
wb_data = load_workbook(SRC, data_only=True)
ws1 = wb_data[wb_data.sheetnames[0]]
ws2 = wb_data[wb_data.sheetnames[1]]

skus_sheet1 = {}
for row in ws1.iter_rows(min_row=2, max_row=ws1.max_row, values_only=False):
    sku_cell = row[1]
    if sku_cell.value is None:
        continue
    sku = str(sku_cell.value).strip()
    if not sku:
        continue
    skus_sheet1[sku] = {
        "row": sku_cell.row,
        "D": row[3].value,  # US Stock
        "E": row[4].value,  # US Landing Cost
        "G": row[6].value,  # China Stock
        "H": row[7].value,  # China FOB Cost
    }

skus_sheet2 = set()
for row in ws2.iter_rows(min_row=2, max_row=ws2.max_row, min_col=2, max_col=2, values_only=True):
    if row[0] is not None:
        skus_sheet2.add(str(row[0]).strip())

brooklyn_only = sorted(skus_sheet1.keys() - skus_sheet2)
print(f"  Found {len(brooklyn_only)} Brooklyn-only SKUs")
wb_data.close()

# ── Shared string index for "/" ───────────────────────────────────────────────
# From sharedStrings.xml: index 8 = "/"
# Non-numeric SKUs are already in shared strings at indices 9-27
# We need to map SKU names to their shared string indices
SHARED_STRING_MAP = {
    "/": "8",
    "88346GT": "9", "89234GT": "10", "89235GT": "11",
    "OD88803T": "12", "OD88834": "13", "OD88836T": "14",
    "OD89139": "15", "OD89140": "16", "OD89141": "17",
    "OD89489": "18", "OD89490": "19", "OD89491": "20",
    "OD89492": "21", "OD89954": "22", "OD89955": "23",
    "OD89956": "24", "OD89957": "25", "OD89958": "26",
    "OD89959": "27",
}

# Style indices from existing sheet2.xml:
# s="5" = Col A (楷体 12pt bold, centered, bordered)
# s="6" = Cols B, D-I (楷体 12pt, centered, bordered)
# s="7" = Col C (宋体 11pt, centered, bordered)
# s="12" = Totals (微软雅黑 14pt bold red)

LAST_DATA_ROW = 87
NUM_NEW = len(brooklyn_only)
NEW_LAST_DATA_ROW = LAST_DATA_ROW + NUM_NEW  # 116
TOTALS_ROW = NEW_LAST_DATA_ROW + 1           # 117


def build_cell_xml(col_letter, row_num, value, style, is_formula=False, is_shared_string=False):
    """Build a <c> element XML string."""
    ref = f"{col_letter}{row_num}"
    parts = [f'<c r="{ref}" s="{style}"']
    if is_shared_string:
        parts.append(f' t="s"><v>{value}</v></c>')
    elif is_formula:
        parts.append(f"><f>{value}</f></c>")
    elif value is not None:
        parts.append(f"><v>{value}</v></c>")
    else:
        parts.append("/>")
    return "".join(parts)


def build_row_xml(row_num, sku, data):
    """Build a complete <row> XML string for a new data row."""
    seq_num = row_num - 1  # row 88 → 87, etc.

    cells = []

    # Col A: sequence number
    cells.append(build_cell_xml("A", row_num, seq_num, "5"))

    # Col B: SKU - numeric or shared string
    if sku in SHARED_STRING_MAP:
        cells.append(build_cell_xml("B", row_num, SHARED_STRING_MAP[sku], "6", is_shared_string=True))
    else:
        cells.append(build_cell_xml("B", row_num, sku, "6"))

    # Col C: PIC (empty)
    cells.append(build_cell_xml("C", row_num, None, "7"))

    # Col D: US Stock
    us_stock = data["D"] if data["D"] is not None else 0
    cells.append(build_cell_xml("D", row_num, us_stock, "6"))

    # Col E: US Landing Cost
    us_cost = data["E"]
    if us_cost is not None and us_cost != "/":
        cells.append(build_cell_xml("E", row_num, us_cost, "6"))
        # Col F: formula
        cells.append(build_cell_xml("F", row_num, f"D{row_num}*E{row_num}", "6", is_formula=True))
    else:
        cells.append(build_cell_xml("E", row_num, SHARED_STRING_MAP["/"], "6", is_shared_string=True))
        cells.append(build_cell_xml("F", row_num, SHARED_STRING_MAP["/"], "6", is_shared_string=True))

    # Col G: China Stock
    cn_stock = data["G"] if data["G"] is not None else 0
    cells.append(build_cell_xml("G", row_num, cn_stock, "6"))

    # Col H: China FOB Cost
    cn_cost = data["H"]
    if cn_cost is not None and cn_cost != "/":
        cells.append(build_cell_xml("H", row_num, cn_cost, "6"))
        # Col I: formula
        cells.append(build_cell_xml("I", row_num, f"G{row_num}*H{row_num}", "6", is_formula=True))
    else:
        cells.append(build_cell_xml("H", row_num, SHARED_STRING_MAP["/"], "6", is_shared_string=True))
        cells.append(build_cell_xml("I", row_num, SHARED_STRING_MAP["/"], "6", is_shared_string=True))

    row_xml = f'<row r="{row_num}" customHeight="1" spans="1:9">' + "".join(cells) + "</row>"
    return row_xml


# ── Step 2: Modify sheet2.xml ─────────────────────────────────────────────────
print("Step 2: Modifying sheet2.xml...")

with zipfile.ZipFile(SRC, "r") as zf:
    sheet2_xml = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")

# Build new rows XML
new_rows_xml = []
for i, sku in enumerate(brooklyn_only):
    row_num = LAST_DATA_ROW + 1 + i  # 88, 89, ..., 116
    new_rows_xml.append(build_row_xml(row_num, sku, skus_sheet1[sku]))

new_rows_str = "\n".join(new_rows_xml)

# Build new totals row (row 117)
totals_row_xml = (
    f'<row r="{TOTALS_ROW}" customHeight="1" spans="1:9">'
    f'<c r="F{TOTALS_ROW}" s="12"><f>SUM(F2:F{NEW_LAST_DATA_ROW})</f></c>'
    f'<c r="I{TOTALS_ROW}" s="12"><f>SUM(I2:I{NEW_LAST_DATA_ROW})</f></c>'
    f"</row>"
)

# Find the old totals row (row 88) and everything after it, replace with new rows + new totals
# Pattern: from <row r="88"...> through the end of </sheetData>
# We want to replace: <row r="88"...>...</row> and rows 89-93, then add our new rows + totals

# Remove rows 88-93 (totals + empty artifact rows) and replace with new data rows + totals
pattern = r'<row r="88".*?</row>(?:\s*<row r="(?:89|9[0-3])".*?</row>)*'
replacement = new_rows_str + "\n" + totals_row_xml
sheet2_xml_new = re.sub(pattern, replacement, sheet2_xml, flags=re.DOTALL)

# Update the dimension ref from A1:I93 to A1:I117
sheet2_xml_new = sheet2_xml_new.replace(
    '<dimension ref="A1:I93"/>',
    f'<dimension ref="A1:I{TOTALS_ROW}"/>'
)

# ── Step 5 (inline): Re-number column A for ALL data rows (1-115) ────────────
# The original data had non-sequential numbering. Fix all col A values.
def fix_col_a(match):
    row_num = int(match.group(1))
    if 2 <= row_num <= NEW_LAST_DATA_ROW:
        expected_seq = row_num - 1
        # Replace the value in <c r="A{row}" s="5"><v>...</v></c>
        return f'<c r="A{row_num}" s="5"><v>{expected_seq}</v></c>'
    return match.group(0)

sheet2_xml_new = re.sub(
    r'<c r="A(\d+)" s="5"><v>\d+</v></c>',
    fix_col_a,
    sheet2_xml_new
)

# Verify the replacement worked
if f'<row r="{LAST_DATA_ROW + 1}"' not in sheet2_xml_new:
    print("  ERROR: Row insertion failed!")
else:
    print(f"  Inserted {NUM_NEW} new data rows (rows {LAST_DATA_ROW+1}-{NEW_LAST_DATA_ROW})")
    print(f"  Totals row at row {TOTALS_ROW}")

# ── Step 3: Handle images (string-based to preserve namespace prefixes) ──────
print("Step 3: Processing images...")

with zipfile.ZipFile(SRC, "r") as zf:
    d1_xml = zf.read("xl/drawings/drawing1.xml").decode("utf-8")
    d1_rels_xml = zf.read("xl/drawings/_rels/drawing1.xml.rels").decode("utf-8")
    d2_xml = zf.read("xl/drawings/drawing2.xml").decode("utf-8")
    d2_rels_xml = zf.read("xl/drawings/_rels/drawing2.xml.rels").decode("utf-8")

# Parse drawing1 rels: rId → target
s1_rels = dict(re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', d1_rels_xml))

# Extract all anchors from drawing1 as raw strings, indexed by from-row (0-based)
s1_anchors_raw = re.findall(r'<xdr:twoCellAnchor[^>]*>.*?</xdr:twoCellAnchor>', d1_xml, re.DOTALL)
s1_row_to_anchor_str = {}
s1_row_to_rid = {}
for anchor_str in s1_anchors_raw:
    from_match = re.search(r'<xdr:from>.*?<xdr:row>(\d+)</xdr:row>', anchor_str, re.DOTALL)
    rid_match = re.search(r'r:embed="(rId\d+)"', anchor_str)
    if from_match and rid_match:
        row_0 = int(from_match.group(1))
        s1_row_to_anchor_str[row_0] = anchor_str
        s1_row_to_rid[row_0] = rid_match.group(1)

# Parse drawing2 rels: get existing targets and max rId
s2_existing_rels = re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', d2_rels_xml)
s2_targets = {target for _, target in s2_existing_rels}
s2_target_to_rid = {target: rid for rid, target in s2_existing_rels}
max_rid_num = max(int(rid[3:]) for rid, _ in s2_existing_rels)

# Get max cNvPr id in drawing2
cnvpr_ids = [int(m) for m in re.findall(r'<xdr:cNvPr id="(\d+)"', d2_xml)]
max_cnvpr_id = max(cnvpr_ids) if cnvpr_ids else 0

# Build new anchor strings and new rel entries
new_anchors = []
new_rels = []
images_added = 0

for i, sku in enumerate(brooklyn_only):
    s1_row_0 = skus_sheet1[sku]["row"] - 1  # 0-indexed
    s2_row_0 = LAST_DATA_ROW + i            # 0-indexed target row

    if s1_row_0 not in s1_row_to_anchor_str:
        continue

    anchor_str = s1_row_to_anchor_str[s1_row_0]
    s1_rid = s1_row_to_rid[s1_row_0]
    s1_target = s1_rels.get(s1_rid, "")

    # Determine rId for Sheet 2
    if s1_target in s2_targets:
        new_rid = s2_target_to_rid[s1_target]
    else:
        max_rid_num += 1
        new_rid = f"rId{max_rid_num}"
        new_rels.append(
            f'<Relationship Id="{new_rid}" '
            f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="{s1_target}"/>'
        )
        s2_targets.add(s1_target)
        s2_target_to_rid[s1_target] = new_rid

    # Modify the anchor string:
    new_anchor = anchor_str

    # 1. Update from-row and to-row
    from_match = re.search(r'<xdr:from>(.*?)</xdr:from>', new_anchor, re.DOTALL)
    to_match = re.search(r'<xdr:to>(.*?)</xdr:to>', new_anchor, re.DOTALL)
    if from_match and to_match:
        orig_from_row = int(re.search(r'<xdr:row>(\d+)</xdr:row>', from_match.group(1)).group(1))
        orig_to_row = int(re.search(r'<xdr:row>(\d+)</xdr:row>', to_match.group(1)).group(1))
        row_span = orig_to_row - orig_from_row

        # Replace from-row
        from_content = from_match.group(1)
        from_content_new = re.sub(r'<xdr:row>\d+</xdr:row>', f'<xdr:row>{s2_row_0}</xdr:row>', from_content)
        new_anchor = new_anchor.replace(f'<xdr:from>{from_match.group(1)}</xdr:from>',
                                        f'<xdr:from>{from_content_new}</xdr:from>')

        # Replace to-row
        to_content = to_match.group(1)
        to_content_new = re.sub(r'<xdr:row>\d+</xdr:row>', f'<xdr:row>{s2_row_0 + row_span}</xdr:row>', to_content)
        new_anchor = new_anchor.replace(f'<xdr:to>{to_match.group(1)}</xdr:to>',
                                        f'<xdr:to>{to_content_new}</xdr:to>')

    # 2. Update rId reference
    new_anchor = re.sub(r'r:embed="rId\d+"', f'r:embed="{new_rid}"', new_anchor)

    # 3. Update cNvPr id and name
    max_cnvpr_id += 1
    new_anchor = re.sub(
        r'<xdr:cNvPr id="\d+" name="[^"]*"',
        f'<xdr:cNvPr id="{max_cnvpr_id}" name="Image {max_cnvpr_id}"',
        new_anchor
    )

    new_anchors.append(new_anchor)
    images_added += 1

# Insert new anchors into drawing2.xml before </xdr:wsDr>
if new_anchors:
    insert_str = "".join(new_anchors)
    d2_xml_new = d2_xml.replace("</xdr:wsDr>", insert_str + "</xdr:wsDr>")
else:
    d2_xml_new = d2_xml

# Insert new rels into drawing2.xml.rels before </Relationships>
if new_rels:
    insert_rels = "".join(new_rels)
    d2_rels_xml_new = d2_rels_xml.replace("</Relationships>", insert_rels + "</Relationships>")
else:
    d2_rels_xml_new = d2_rels_xml

print(f"  Added {images_added} image references to drawing2.xml")

# ── Step 4: Write the output file ────────────────────────────────────────────
print("Step 4: Writing output file...")

tmpdir = tempfile.mkdtemp()
tmp_out = os.path.join(tmpdir, "output.xlsx")

with zipfile.ZipFile(SRC, "r") as zf_in:
    with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_DEFLATED) as zf_out:
        for item in zf_in.namelist():
            if item == "xl/worksheets/sheet2.xml":
                zf_out.writestr(item, sheet2_xml_new.encode("utf-8"))
            elif item == "xl/drawings/drawing2.xml":
                zf_out.writestr(item, d2_xml_new.encode("utf-8"))
            elif item == "xl/drawings/_rels/drawing2.xml.rels":
                zf_out.writestr(item, d2_rels_xml_new.encode("utf-8"))
            else:
                zf_out.writestr(item, zf_in.read(item))

shutil.move(tmp_out, DST)
shutil.rmtree(tmpdir)

# ── Summary ──────────────────────────────────────────────────────────────────
print(f"\nDone! Saved to: {DST}")
print(f"  Sheet 2 now has {LAST_DATA_ROW - 1 + NUM_NEW} data rows (rows 2-{NEW_LAST_DATA_ROW})")
print(f"  Totals row at row {TOTALS_ROW} with =SUM(F2:F{NEW_LAST_DATA_ROW}) and =SUM(I2:I{NEW_LAST_DATA_ROW})")
print(f"  Column A numbered 1-{LAST_DATA_ROW - 1 + NUM_NEW}")
print(f"  {images_added} images added")
print(f"\nBrooklyn-only SKUs added:")
for sku in brooklyn_only:
    print(f"  {sku}")
