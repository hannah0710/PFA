"""Reading the Google Sheet the team keeps the Temu SKUs and listings in.

The sheet is shared "anyone with the link can view", so each tab is read as
CSV from its export link — no Google login, read only. Which sheet and which
tabs (by gid, the number after `#gid=` in a tab's URL) is set in 设置.
"""

import csv
import io
import re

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


def fetch(url: str, summary_gid: str, listing_gid: str) -> Workbook:
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        summary = read_tab(url, summary_gid, client)
        listing = read_tab(url, listing_gid, client)
    return parse(summary, listing)
