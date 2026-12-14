"""Reading the Google Sheet the team keeps the Temu SKUs and listings in.

The sheet is shared "anyone with the link can view", so each tab is read as
CSV from its export link — no Google login, read only. Which sheet and which
tabs (by gid, the number after `#gid=` in a tab's URL) is set in 设置.
"""

import csv
import io
import re
from typing import Optional

import httpx

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management.catalog import Workbook, parse

_ID = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")


class SheetError(RuntimeError):
    pass


def sheet_id(url: str) -> str:
    m = _ID.search(url or "")
    if not m:
        raise SheetError(tr("表格链接不对，应该像 https://docs.google.com/spreadsheets/d/…/edit",
                            "Not a Google Sheets link; it should look like https://docs.google.com/spreadsheets/d/…/edit"))
    return m.group(1)


def export_url(url: str, gid: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sheet_id(url)}/export?format=csv&gid={gid}"


def read_tab(url: str, gid: str, client: httpx.Client) -> list[list[str]]:
    response = client.get(export_url(url, gid))
    kind = response.headers.get("content-type", "")
    if response.status_code != 200 or "html" in kind:
        # A private sheet answers with Google's sign-in page.
        raise SheetError(tr(
            f"读不到表格的这个标签页（gid {gid}，HTTP {response.status_code}）。请确认表格是“知道链接的任何人可查看”，gid 也对。",
            f"Couldn't read tab gid {gid} (HTTP {response.status_code}). Check that the sheet is shared 'anyone with the link can view' and the gid is right.",
        ))
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


_SIZE = re.compile(r"(-\d+x\d+)?(\.(?:jpe?g|png|webp|gif))(!\d+x\d+)?$", re.I)


def image_base(url: str) -> str:
    """A res.pfa.com picture link without its size and query:
    '…/4971201091003803798-600x600.jpg?rn=1' and '….jpg!800x800' → '…/4971201091003803798.jpg'.
    The pages add '!200x200' / '!800x800' for the size they need."""
    url = (url or "").strip().split("?")[0]
    if not url:
        return ""
    if url.startswith("/"):
        url = "https://res.pfa.com" + url
    return _SIZE.sub(lambda m: m.group(2), url)


def read_images(url: str, gid: str, client: httpx.Client) -> dict[str, str]:
    """{SKU: picture} from a tab whose SKU cells link to the SKU's picture
    (the Product Info tab). Links don't survive a CSV export, so this tab is
    read as xlsx (one tab, about half a megabyte)."""
    import openpyxl

    response = client.get(f"https://docs.google.com/spreadsheets/d/{sheet_id(url)}/export?format=xlsx&gid={gid}")
    if response.status_code != 200 or "html" in response.headers.get("content-type", ""):
        raise SheetError(tr(f"读不到图片所在的标签页（gid {gid}，HTTP {response.status_code}）。",
                            f"Couldn't read the picture tab (gid {gid}, HTTP {response.status_code})."))
    ws = openpyxl.load_workbook(io.BytesIO(response.content)).worksheets[0]
    out: dict[str, str] = {}
    for row in ws.iter_rows(min_row=1, max_col=1):
        cell = row[0]
        sku = str(cell.value or "").strip().upper()
        link = cell.hyperlink.target if cell.hyperlink is not None else None
        if sku and link and "res.pfa.com" in link and sku not in out:
            out[sku] = image_base(link)
    return out


def fetch(url: str, summary_gid: str, listing_gid: str, images_gid: Optional[str] = None) -> Workbook:
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        summary = read_tab(url, summary_gid, client)
        listing = read_tab(url, listing_gid, client)
        wb = parse(summary, listing)
        if images_gid:
            try:
                wb.images = read_images(url, images_gid, client)
            except Exception as exc:  # pictures are a nice-to-have; the catalog still syncs
                wb.image_error = str(exc)
    return wb
