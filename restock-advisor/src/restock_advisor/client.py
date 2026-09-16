"""HTTP client for the sales/restock analysis endpoints.

The portal's grid posts two JSON strings in a form body — `pageInfo` and
`filter` — and gets back `{"rows": [...], "total": N}`. Errors come back as
HTTP 200 with `{"success": false, "errorCode": N}`, so every response has to be
inspected rather than relying on raise_for_status.
"""

import json
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from restock_advisor.config import (
    ARRIVALS_MODEL_URL,
    ARRIVALS_PAGED_URL,
    DEFAULT_PAGE_SIZE,
    IDENTITY_KEY,
    LANG_EN,
    MODEL_URL,
    PAGED_URL,
    SERVICE,
    SORT_FIELD,
)

# From the portal's own errorCode enum.
ERROR_LOGIN_EXPIRED = 1003
ERROR_UNLOGIN = 1004
ERROR_UNAUTHORIZED = 1005
_AUTH_ERRORS = {ERROR_LOGIN_EXPIRED, ERROR_UNLOGIN, ERROR_UNAUTHORIZED}

#: A page over the whole catalog (no `--top` cap) sorts and aggregates across
#: every matching product server-side, and can genuinely take longer than a
#: small top-N pull — this is not a hung connection, just a slow query. One
#: retry also covers an ordinary dropped connection on a long-running pull.
_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 5.0
_RETRYABLE_EXCEPTIONS = (httpx.TimeoutException, httpx.ConnectError)


class PfaApiError(RuntimeError):
    def __init__(self, error_code: Optional[int], message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(f"{error_code}: {message}")

    @property
    def is_auth_error(self) -> bool:
        return self.error_code in _AUTH_ERRORS


def _local_offset_hours() -> int:
    offset = datetime.now(timezone.utc).astimezone().utcoffset()
    return int(offset.total_seconds() // 3600) if offset else 0


class RestockClient:
    """Talks to the report endpoints as the logged-in user."""

    def __init__(self, token: str, timeout: float = 240.0):
        self._client = httpx.Client(
            timeout=timeout,
            headers={
                IDENTITY_KEY: token,
                "service": SERVICE,
                "lang": LANG_EN,
                "offset_hours": str(_local_offset_hours()),
            },
        )
        self._model: Optional[dict] = None
        self._arrivals_filter: Optional[dict] = None

    def __enter__(self) -> "RestockClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _get(self, url: str) -> httpx.Response:
        return self._request("GET", url)

    def _post(self, url: str, data: dict) -> httpx.Response:
        return self._request("POST", url, data=data)

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """GET/POST with a short retry on a timeout or dropped connection.

        Only retries the transport-level failures above — a real error from
        the server (auth, bad filter) comes back as HTTP 200 with an
        errorCode and is handled by `_unwrap`, not here.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(_MAX_ATTEMPTS):
            try:
                return self._client.request(method, url, **kwargs)
            except _RETRYABLE_EXCEPTIONS as exc:
                last_exc = exc
                if attempt < _MAX_ATTEMPTS - 1:
                    time.sleep(_RETRY_BACKOFF_SECONDS * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    def _unwrap(self, response: httpx.Response) -> Any:
        # The error envelope has to be read before the status code is judged:
        # failures arrive as HTTP 200 *and* as HTTP 500, both carrying
        # {success:false, errorCode, message}. Checking the status first turns
        # a readable "session expired" into a bare HTTPStatusError.
        payload: Any = None
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict) and payload.get("success") is False:
            raise PfaApiError(payload.get("errorCode"), payload.get("message", ""))

        response.raise_for_status()
        return payload

    def fetch_model(self) -> dict:
        """The page's own model: the default filter plus the warehouse,
        category, corp and customer lists.

        Cached for the life of the client. Doubles as a cheap token check — it
        fails with an auth errorCode when the identity is stale.
        """
        if self._model is None:
            self._model = self._unwrap(self._get(MODEL_URL))
        return self._model

    def base_filter(self, **overrides) -> dict:
        """The server's own default filter, optionally overridden.

        Not optional scaffolding: the query needs `stockWarehouseIds` and
        `shippingWarehouseIds` populated or it builds malformed SQL and answers
        500. Taking the whole filter from the model is also what the page does
        on load, so this tracks any future change to their defaults — including
        which corps and warehouses this account may see.
        """
        filter_ = dict(self.fetch_model().get("filter") or {})
        filter_.update(overrides)
        return filter_

    def warehouse_names(self) -> dict[str, str]:
        """{warehouseId: name} from the model, for labelling."""
        return {
            w["key"]: w["name"] for w in self.fetch_model().get("warehouses") or []
        }

    def fetch_page(
        self,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        sort: str = SORT_FIELD,
        order: str = "desc",
        filter_: Optional[dict] = None,
    ) -> tuple[list[dict], int]:
        """One page of grid rows. Returns (rows, total)."""
        page_info = {"page": page, "pageSize": page_size, "sort": sort, "order": order}
        body = {
            "pageInfo": json.dumps(page_info),
            "filter": json.dumps(
                filter_ if filter_ is not None else self.base_filter()
            ),
        }
        payload = self._unwrap(self._post(PAGED_URL, body))
        return payload.get("rows") or [], payload.get("total") or 0

    def fetch_top(
        self, n: int, filter_: Optional[dict] = None
    ) -> tuple[list[dict], int]:
        """The n best sellers by last-7-day qty, ordered server-side."""
        rows, total = self.fetch_page(page=1, page_size=n, filter_=filter_)
        return rows[:n], total

    def fetch_expected_arrivals(
        self, product_id: str, product_number: str, warehouse_id: str
    ) -> list[dict]:
        """Incoming shipments for one product at one warehouse.

        The restock report carries no delivery dates, so this detail view is the
        only place an arrival schedule can be read. Its own model supplies the
        base filter, which the page merges the product and warehouse into.
        """
        if self._arrivals_filter is None:
            model = self._unwrap(self._get(ARRIVALS_MODEL_URL))
            self._arrivals_filter = dict((model or {}).get("filter") or {})

        filter_ = {
            **self._arrivals_filter,
            "warehouseId": warehouse_id,
            "retailProductId": product_id,
            "retailProductNumber": product_number,
        }
        body = {
            "pageInfo": json.dumps(
                {"page": 1, "pageSize": 100, "sort": "systemNumber", "order": "asc"}
            ),
            "filter": json.dumps(filter_),
        }
        payload = self._unwrap(self._post(ARRIVALS_PAGED_URL, body))
        return payload.get("rows") or []

    def fetch_all(
        self, page_size: int = DEFAULT_PAGE_SIZE, filter_: Optional[dict] = None
    ) -> list[dict]:
        """Every row, paged until exhausted."""
        rows: list[dict] = []
        page = 1
        while True:
            batch, total = self.fetch_page(
                page=page, page_size=page_size, filter_=filter_
            )
            rows.extend(batch)
            if not batch or len(rows) >= total:
                return rows
            page += 1
