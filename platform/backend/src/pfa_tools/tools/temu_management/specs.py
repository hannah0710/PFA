"""Listing sizes and weights kept in the Google Sheet, so everyone's copy of
the tool shows the same numbers.

The sheet's "Listing Specs" tab is the source of truth (one row per listing);
"Listing Spec Log" gets one row per change. Both are read and written through
the Apps Script in apps_script/Code.gs, deployed as a web app on the sheet —
the tool's own access to the sheet is read only. The script URL and its secret
are set in 设置.

- An edit on the listings page is saved here and written to the sheet at once.
  If that fails (offline, script not set up) the listing is marked unsynced
  and written on the next sync.
- Each sync first writes the unsynced listings, then reads the tab back: what
  the sheet says (including edits made directly in the sheet) wins.

Rows are matched by Key: "temu:<Temu SKU ID>", or "item:<ITEM NO.>|<name>"
for a listing without one — derived from the Listing tab, so every copy of
the tool computes the same key. A row whose key no longer matches (the name
or Temu SKU ID was changed in the Listing tab) falls back to its `#`, unless
the listing already has a row under its current key.
"""

from datetime import datetime
from typing import Optional

import httpx

from pfa_tools.core.i18n import tr

FIELDS = {  # sheet column → listing field
    "L (in)": "length_in", "W (in)": "width_in", "H (in)": "height_in",
    "Weight lb": "weight_lb", "Weight oz": "weight_oz", "Note": "note",
}


class SpecsError(RuntimeError):
    pass


def key(listing: dict) -> str:
    if listing.get("temu_sku_id"):
        return f"temu:{listing['temu_sku_id']}"
    return f"item:{listing.get('item_no') or ''}|{listing.get('name') or ''}"


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def row(listing: dict, by: str, at: Optional[str] = None) -> dict:
    lb, oz = listing.get("weight_lb"), listing.get("weight_oz")
    total = None if lb is None and oz is None else round((lb or 0) + (oz or 0) / 16, 3)
    return {
        "Key": key(listing), "#": listing.get("listing_no"), "Temu SKU ID": listing.get("temu_sku_id") or "",
        "Listing": listing.get("name") or "", "ITEM NO.": listing.get("item_no") or "",
        "L (in)": listing.get("length_in"), "W (in)": listing.get("width_in"), "H (in)": listing.get("height_in"),
        "Weight lb": lb, "Weight oz": oz, "Total lb": total, "Note": listing.get("note") or "",
        "Updated": at or listing.get("updated_at") or "", "Updated by": by,
    }


def log_rows(listing: dict, changes: list[tuple[str, object, object]], by: str, at: str) -> list[dict]:
    names = {v: k for k, v in FIELDS.items()}
    return [{"Time": at, "By": by, "Key": key(listing), "#": listing.get("listing_no"), "Listing": listing.get("name"),
             "Field": names.get(f, f), "Old": "" if old is None else old, "New": "" if new is None else new}
            for f, old, new in changes]


def values(sheet_row: dict) -> dict:
    """A sheet row's fields in the listing's terms."""
    out = {}
    for col, field in FIELDS.items():
        v = sheet_row.get(col)
        out[field] = (str(v).strip() if v is not None else "") if field == "note" else _num(v)
    return out


class Client:
    def __init__(self, url: str, token: str, timeout: float = 45.0):
        if not url or not token:
            raise SpecsError(tr("还没设置表格同步（Apps Script 网址和密钥）。", "Sheet sync isn't set up (Apps Script URL and secret)."))
        self.url, self.token = url.strip(), token.strip()
        self._http = httpx.Client(timeout=timeout, follow_redirects=True)

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc) -> None:
        self._http.close()

    def _check(self, response: httpx.Response) -> dict:
        try:
            payload = response.json()
        except ValueError:
            raise SpecsError(tr(f"Apps Script 没有返回数据（HTTP {response.status_code}）。请确认网址是“部署 → 网页应用”的网址，访问权限是“任何人”。",
                                f"The Apps Script returned no data (HTTP {response.status_code}). Check the URL is the web app deployment URL with access 'Anyone'."))
        if not payload.get("ok"):
            raise SpecsError(tr(f"Apps Script 拒绝了请求：{payload.get('error')}（密钥对吗？）",
                                f"The Apps Script refused: {payload.get('error')} (is the secret right?)"))
        return payload

    def fetch(self) -> list[dict]:
        return self._check(self._http.get(self.url, params={"token": self.token}))["rows"]

    def push(self, rows: list[dict], log: Optional[list[dict]] = None) -> dict:
        return self._check(self._http.post(self.url, json={"token": self.token, "rows": rows, "log": log or []}))


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
