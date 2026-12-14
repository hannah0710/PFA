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
