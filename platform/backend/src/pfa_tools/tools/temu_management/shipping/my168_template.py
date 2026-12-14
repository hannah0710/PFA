"""Fill my168's own online-order template.

my168 builds the import template for each customer ("Custom Template
Download"): a header row on Sheet1, hidden sheets listing the shops,
warehouses and sample-order choices, and dropdowns from them. A workbook made
from scratch with the same headers is refused ("1001: Order Excel format
error"), so the rows are written into the downloaded template itself, as XML,
leaving everything else exactly as my168 made it. Text goes into the shared
string table, as in the template; numbers stay numbers.

The last template downloaded is kept on disk so the page's manual import file
uses it too.
"""

import io
import re
import zipfile
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape

from pfa_tools.core.config import tool_dir

SHEET = "xl/worksheets/sheet1.xml"
STRINGS = "xl/sharedStrings.xml"


class TemplateError(ValueError):
    pass


def saved_path() -> Path:
    return tool_dir("temu_management") / "my168_order_template.xlsx"


def save(template: bytes) -> None:
    saved_path().write_bytes(template)


def saved() -> Optional[bytes]:
    p = saved_path()
    return p.read_bytes() if p.exists() else None


def _col(ref: str) -> str:
    return re.match(r"[A-Z]+", ref).group(0)  # type: ignore[union-attr]


def _col_index(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def _strings(xml: str) -> list[str]:
    out = []
    for si in re.findall(r"<si>(.*?)</si>", xml, re.S):
        out.append("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
    return out


def headers(template: bytes) -> dict[str, str]:
    """Header text → column letter, from the template's first row."""
    with zipfile.ZipFile(io.BytesIO(template)) as z:
        sheet = z.read(SHEET).decode("utf-8-sig")
        strings = _strings(z.read(STRINGS).decode("utf-8-sig")) if STRINGS in z.namelist() else []
    row1 = re.search(r'<row [^>]*r="1"[^>]*>(.*?)</row>', sheet, re.S)
    if not row1:
        raise TemplateError("my168 template has no header row")
    out: dict[str, str] = {}
    for attrs, body in re.findall(r"<c ([^>]*)>(.*?)</c>", row1.group(1), re.S):
        ref = re.search(r'r="([A-Z]+)1"', attrs)
        v = re.search(r"<v>(.*?)</v>", body)
        if not ref or not v:
            continue
        text = strings[int(v.group(1))] if 't="s"' in attrs else v.group(1)
        out[text.strip()] = ref.group(1)
    return out


def fill(template: bytes, rows: list[dict[str, Any]]) -> bytes:
    """The template with `rows` (header text → value) from row 2 down."""
    cols = headers(template)
    missing = {k for r in rows for k, v in r.items() if v not in (None, "")} - cols.keys()
    if missing:
        raise TemplateError(f"my168 template has no column {', '.join(sorted(missing))}")
    src = zipfile.ZipFile(io.BytesIO(template))
    sheet = src.read(SHEET).decode("utf-8-sig")
    strings_xml = src.read(STRINGS).decode("utf-8-sig")
    strings = _strings(strings_xml)
    index = {s: i for i, s in enumerate(strings)}
    added: list[str] = []
    refs = 0

    def sid(text: str) -> int:
        if text not in index:
            index[text] = len(strings) + len(added)
            added.append(text)
        return index[text]

    xml_rows = []
    for n, row in enumerate(rows, start=2):
        cells = []
        for header, value in sorted(row.items(), key=lambda kv: _col_index(cols.get(kv[0], "ZZZ"))):
            if value is None or value == "":
                continue
            ref = f"{cols[header]}{n}"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="s"><v>{sid(str(value))}</v></c>')
                refs += 1
        xml_rows.append(f'<row r="{n}">{"".join(cells)}</row>')

    # Drop any rows past the header (an empty template has none), then add ours.
    def put_rows(m: re.Match) -> str:
        body = m.group(1) or ""
        header = re.search(r'<row [^>]*r="1"[^>]*>.*?</row>', body, re.S)
        return "<sheetData>" + (header.group(0) if header else "") + "".join(xml_rows) + "</sheetData>"

    sheet = re.sub(r"<sheetData>(.*?)</sheetData>|<sheetData\s*/>", put_rows, sheet, count=1, flags=re.S)
    last_col = max(cols.values(), key=_col_index)
    sheet = re.sub(r'<dimension ref="[^"]*"/>', f'<dimension ref="A1:{last_col}{max(1, len(rows) + 1)}"/>', sheet, count=1)

    new_si = "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in added)
    strings_xml = strings_xml.replace("</sst>", new_si + "</sst>", 1)
    m = re.search(r'count="(\d+)"', strings_xml)
    if m:
        strings_xml = strings_xml.replace(m.group(0), f'count="{int(m.group(1)) + refs}"', 1)
    strings_xml = re.sub(r'uniqueCount="\d+"', f'uniqueCount="{len(strings) + len(added)}"', strings_xml, count=1)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if item.filename == SHEET:
                data = sheet.encode("utf-8")
            elif item.filename == STRINGS:
                data = strings_xml.encode("utf-8")
            else:
                data = src.read(item.filename)
            dst.writestr(item, data)
    src.close()
    return out.getvalue()
