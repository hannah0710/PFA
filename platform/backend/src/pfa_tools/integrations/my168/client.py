"""HTTP client for my168.com's API (host my168.com, read from the site's own JS
bundle, https://www.my168.com/_nuxt/*.js).

Every call is a POST with a multipart form body; list endpoints take two JSON
strings, `filter` and `pageInfo` ({page, pageSize, sort, order}), and answer
`{datas, pageInfo}` where pageInfo.amount is the row total. Headers, as the
site's identityStore.getHeaders() builds them: ide (token), lang, service
"YesShop", area (company id), hostname, offset_hours. Errors come back as
`{success: false, errorCode, message}`; 1002–1006 mean the login is gone.

Endpoints used:
- OnlineWarehouses/onlineWarehouseSelectAsEnumObjects (useWarehouseId=true — the
  site passes `true`; without it the keys differ and lists come back empty)
- OnlineStocks/OnlineStockPaged — filter {customerCode, number, name,
  warehouseIds, queryTypes}; rows {number (retail SKU), name, sum: [per
  warehouse: warehouseName, quantityAvailable, quantityOutbounding,
  quantityAbnormal, quantityWaitReceive, quantityWholesaleAvaialble (sic),
  quantityOrderLock, rate (case pack)]}
- OnlineOrders/OnlineOrderPaged — orders (no lines): number, shopName,
  platformName, warehouseName, status / statusName, createTime …
- OnlineOrders/OnlineOrderGet (id) — one order with `subs`: shopProductNumber
  (the Temu SKU ID), shopProductName, quantity, productNumber, and `items`
  (the retail SKUs and pieces the line ships).
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional, TypeVar

import httpx

from pfa_tools.integrations.my168.auth import Session

API = "https://my168.com"
SERVICE = "YesShop"
LANG_EN = "83713766-C9E0-4B3C-BD6D-0808836ADC45_en"

WAREHOUSES = f"{API}/OnlineWarehouses/onlineWarehouseSelectAsEnumObjects"
STOCK_PAGED = f"{API}/OnlineStocks/OnlineStockPaged"
ORDER_PAGED = f"{API}/OnlineOrders/OnlineOrderPaged"
ORDER_GET = f"{API}/OnlineOrders/OnlineOrderGet"

# For the TEMU → my168 shipping tool (tools/temu_management/shipping). Writes
# answer {success, value, message, errorCode}; their JSON goes in `command` /
# `submit`.
USER_INFO = f"{API}/Identities/UserInfoGet"
SHOPS = f"{API}/OnlineShops/OnlineShopSelectAsEnumObjects"  # isAll
#: Shop products ("My Products"): number = the shop's SKU (the Temu SKU ID),
#: subs = the retail SKUs (`<ITEM NO.>-A`) and how many of each one ships.
PRODUCT_PAGED = f"{API}/OnlineProducts/OnlineProductPaged"
PRODUCT_ADD = f"{API}/OnlineProducts/OnlineProductAdd"  # command
#: A catalog product by number, e.g. "OS140-K-A" — null if none.
PRODUCT_BY_NUMBER = f"{API}/Products/ProductGetByNumber"  # number
#: Online-order import: the "custom template" xlsx as `file`; rejected rows
#: come back as a file at value.failFileUrl (fetch with FILE_DOWNLOAD).
ORDER_IMPORT = f"{API}/OnlineOrders/OnlineOrderImport"
#: The customer's own import template (a GET, signed with the header fields as
#: query parameters, like the site's "Custom Template Download" link). Import
#: refuses a look-alike workbook, so rows are written into this one.
ORDER_TEMPLATE = f"{API}/OnlineOrders/OnlineOrderCustomExcelTemplateDownload"
ORDER_BY_NUMBER = f"{API}/OnlineOrders/OnlineOrderGetByNumber"  # number — null if none
#: "Confirm" hands orders to the warehouse: submit = {onlineOrderIds}.
ORDER_CONFIRM = f"{API}/OnlineOrders/OnlineOrderConfirm"
FILE_DOWNLOAD = f"{API}/Common/FileDownload"  # path
#: Label PDFs (own host): submit = {customerId}, `files` = the PDFs; my168
#: attaches each label to the order with that tracking number.
WAYBILL_IMPORT = "https://waybill.pfa.com/Waybills/WaybillImport"

#: The online-order import template's columns, in order.
ORDER_TEMPLATE_COLUMNS = [
    "Shop Name", "Shipping Warehouse", "Order Number", "Product SKU", "Quantity",
    "Tracking Number", "Shipping Time", "Sample Order", "Order Status", "Product SKU ID",
    "Order Creation Time", "Required Latest Shipping Time", "Recipient Zip Code",
    "Recipient Name", "Recipient Phone", "Delivery Address 1", "Delivery Address 2",
    "City", "State", "Country", "Length (inches)", "Width (inches)", "Height (inches)",
    "Weight (ounces)", "DC Number", "Remarks",
]

AUTH_ERRORS = {1002, 1003, 1004, 1005, 1006}
_RETRYABLE = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError)

T = TypeVar("T")
R = TypeVar("R")


class My168Error(RuntimeError):
    def __init__(self, error_code: Optional[int], message: str):
        self.error_code = error_code
        super().__init__(f"{error_code}: {message}")

    @property
    def is_auth_error(self) -> bool:
        return self.error_code in AUTH_ERRORS


def _offset_hours() -> int:
    offset = datetime.now(timezone.utc).astimezone().utcoffset()
    return int(offset.total_seconds() // 3600) if offset else 0


class My168Client:
    def __init__(self, session: Session, concurrency: int = 6, timeout: float = 90.0):
        self.concurrency = max(1, concurrency)
        self.requests = 0
        self._client = httpx.Client(
            timeout=timeout,
            headers={
                "ide": session.token,
                "lang": LANG_EN,
                "service": SERVICE,
                "area": session.area,
                "hostname": "www.my168.com",
                "offset_hours": str(_offset_hours()),
            },
            limits=httpx.Limits(max_connections=self.concurrency + 2),
        )

    def __enter__(self) -> "My168Client":
        return self

    def __exit__(self, *exc) -> None:
        self._client.close()

    def post(self, url: str, **form) -> Any:
        # The site always sends multipart/form-data, even for no fields.
        files = {k: (None, v if isinstance(v, str) else json.dumps(v)) for k, v in form.items()} or {"_": (None, "")}
        last: Optional[Exception] = None
        for attempt in range(3):
            try:
                response = self._client.post(url, files=files)
                self.requests += 1
                break
            except _RETRYABLE as exc:
                last = exc
                time.sleep(2.0 * (attempt + 1))
        else:
            assert last is not None
            raise last
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("success") is False:
            raise My168Error(payload.get("errorCode"), payload.get("message", ""))
        response.raise_for_status()
        return payload

    def paged(self, url: str, filter_: dict, page_size: int = 200, max_pages: int = 200) -> list[dict]:
        rows: list[dict] = []
        for page in range(1, max_pages + 1):
            payload = self.post(url, filter=json.dumps(filter_),
                                pageInfo=json.dumps({"page": page, "pageSize": page_size, "sort": "", "order": ""})) or {}
            payload = payload.get("pagedResult", payload)
            batch = payload.get("datas") or []
            rows.extend(batch)
            total = (payload.get("pageInfo") or {}).get("amount") or 0
            if not batch or len(rows) >= total:
                break
        return rows

    def warehouses(self) -> list[dict]:
        return self.post(WAREHOUSES, useWarehouseId="true") or []

    def map(self, fn: Callable[[T], R], items: Iterable[T], progress: Optional[Callable[[int, int], None]] = None) -> list[R]:
        items = list(items)
        out: list[Optional[R]] = [None] * len(items)
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            futures = {pool.submit(fn, it): i for i, it in enumerate(items)}
            done = 0
            try:
                for f in as_completed(futures):
                    out[futures[f]] = f.result()
                    done += 1
                    if progress:
                        progress(done, len(items))
            except BaseException:
                for f in futures:
                    f.cancel()
                raise
        return out  # type: ignore[return-value]

    # --- for the shipping tool ----------------------------------------------

    @staticmethod
    def value(payload: Any) -> Any:
        """A write's `value`; a read's payload as it is."""
        if isinstance(payload, dict) and "success" in payload and "value" in payload:
            return payload["value"]
        return payload

    def lookup(self, url: str, tries: int = 3, **form) -> Any:
        """A read that is safe to repeat: my168 now and then answers a good
        lookup with an odd error code (seen: 258), so try again unless the
        error is about the login."""
        for attempt in range(tries):
            try:
                return self.value(self.post(url, **form))
            except My168Error as exc:
                if exc.is_auth_error or attempt == tries - 1:
                    raise
                time.sleep(2.0 * (attempt + 1))

    def upload(self, url: str, files: list[tuple[str, tuple]], **form) -> Any:
        """A multipart POST with files (several may share a field name). Sent
        once: a write is never repeated."""
        parts = [(k, (None, v if isinstance(v, str) else json.dumps(v))) for k, v in form.items()] + files
        response = self._client.post(url, files=parts)
        self.requests += 1
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("success") is False:
            raise My168Error(payload.get("errorCode"), payload.get("message", ""))
        response.raise_for_status()
        return self.value(payload)

    def user_info(self) -> dict:
        return self.value(self.post(USER_INFO)) or {}

    def shops(self) -> list[dict]:
        return self.value(self.post(SHOPS, isAll="false")) or []

    def online_products(self) -> list[dict]:
        return self.paged(PRODUCT_PAGED, {})

    def product_by_number(self, number: str) -> Optional[dict]:
        return self.lookup(PRODUCT_BY_NUMBER, number=number) or None

    def order_by_number(self, number: str) -> Optional[dict]:
        return self.lookup(ORDER_BY_NUMBER, number=number) or None

    def download(self, path: str) -> bytes:
        response = self._client.get(FILE_DOWNLOAD, params={"path": path})
        response.raise_for_status()
        return response.content

    def order_template(self) -> bytes:
        keys = ("ide", "lang", "service", "area", "hostname")
        params = {k: self._client.headers[k] for k in keys if k in self._client.headers}
        response = self._client.get(ORDER_TEMPLATE, params=params)
        self.requests += 1
        response.raise_for_status()
        if not response.content.startswith(b"PK"):
            raise My168Error(None, "my168 did not send the order template (not an xlsx)")
        return response.content

    def add_online_product(self, command: dict) -> dict:
        return self.value(self.post(PRODUCT_ADD, command=json.dumps(command))) or {}

    def import_orders(self, xlsx: bytes, filename: str = "orders.xlsx") -> dict:
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return self.upload(ORDER_IMPORT, [("file", (filename, xlsx, mime))]) or {}

    def import_waybills(self, customer_id: str, pdfs: list[tuple[str, bytes]]) -> Any:
        files = [("files", (name, data, "application/pdf")) for name, data in pdfs]
        return self.upload(WAYBILL_IMPORT, files, submit=json.dumps({"customerId": customer_id}))

    def confirm_orders(self, order_ids: list[str]) -> list[dict]:
        return self.value(self.post(ORDER_CONFIRM, submit=json.dumps({"onlineOrderIds": order_ids}))) or []
