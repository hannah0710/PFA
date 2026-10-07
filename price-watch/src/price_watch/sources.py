"""Where a price snapshot comes from.

Today there is one source: the portal's own product list, called as the
logged-in user. When the open API grows a price endpoint (see
docs/price-api-request.md) a second source can return the same `Snapshot`
without a login, and nothing downstream changes.
"""

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from price_watch.config import (
    IDENTITY_KEY,
    LANG_EN,
    MODEL_URL,
    PAGE_SIZE,
    PAGED_URL,
    PRICE_DETAIL_URL,
    SERVICE,
)

# From the portal's own errorCode enum.
_AUTH_ERRORS = {1003, 1004, 1005}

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


@dataclass
class Product:
    sku: str
    product_id: str
    name: str
    english_name: str
    category: str
    currency: str
    sale_price: Optional[float]
    sale_min_price: Optional[float]
    special_price: Optional[float]
    cost_price: Optional[float]
    enabled: bool


@dataclass
class TierPrice:
    sku: str
    tier: int
    case_price: Optional[float]
    inner_pack_price: Optional[float]
    piece_price: Optional[float]
    suggest_retail_price: Optional[float]
    update_time: Optional[str]
    operator_id: Optional[str]


@dataclass
class Snapshot:
    source: str
    filter_: dict
    raw_rows: list[dict]
    products: list[Product] = field(default_factory=list)
    prices: list[TierPrice] = field(default_factory=list)
    duplicate_skus: list[str] = field(default_factory=list)


def parse_rows(rows: list[dict]) -> tuple[list[Product], list[TierPrice], list[str]]:
    """Flatten ProductPaged rows into products and per-tier prices.

    A row's `prices` array is keyed by `customerCategoryType`, never by
    position — the order differs from product to product. A product number
    seen twice keeps its first row and is reported back as a duplicate.
    """
    products: list[Product] = []
    prices: list[TierPrice] = []
    seen: set[str] = set()
    duplicates: list[str] = []

    for row in rows:
        sku = str(row.get("number") or "").strip()
        if not sku:
            continue
        if sku in seen:
            duplicates.append(sku)
            continue
        seen.add(sku)

        products.append(
            Product(
                sku=sku,
                product_id=row.get("id") or "",
                name=row.get("name") or "",
                english_name=row.get("englishName") or "",
                category=row.get("categoryEnglishName") or row.get("categoryName") or "",
                currency=row.get("saleCurrencyCode") or "",
                sale_price=row.get("salePrice"),
                sale_min_price=row.get("saleMinPrice"),
                special_price=row.get("specialPrice"),
                cost_price=row.get("costPrice"),
                enabled=bool(row.get("enabled")),
            )
        )

        tiers_seen: set[int] = set()
        for price in row.get("prices") or []:
            tier = price.get("customerCategoryType")
            if tier is None or tier in tiers_seen:
                continue
            tiers_seen.add(tier)
            prices.append(
                TierPrice(
                    sku=sku,
                    tier=int(tier),
                    case_price=price.get("casePrice"),
                    inner_pack_price=price.get("innerPackPrice"),
                    piece_price=price.get("piecePrice"),
                    suggest_retail_price=price.get("suggestRetailPrice"),
                    update_time=price.get("updateTime"),
                    operator_id=price.get("operatorId"),
                )
            )

    return products, prices, duplicates


def _local_offset_hours() -> int:
    offset = datetime.now(timezone.utc).astimezone().utcoffset()
    return int(offset.total_seconds() // 3600) if offset else 0


class PortalSource:
    """The portal's product list, read as the logged-in user. Read-only."""

    name = "portal"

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

    def __enter__(self) -> "PortalSource":
        return self

    def __exit__(self, *exc_info) -> None:
        self._client.close()

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """GET/POST with a short retry on a timeout or dropped connection."""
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
        # Failures arrive as HTTP 200 *and* as HTTP 500, both carrying
        # {success:false, errorCode, message}, so read the envelope first.
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict) and payload.get("success") is False:
            raise PfaApiError(payload.get("errorCode"), payload.get("message", ""))

        response.raise_for_status()
        return payload

    def fetch(self, progress=None) -> Snapshot:
        """Every product under the page's own default filter, with prices."""
        model = self._unwrap(self._request("GET", MODEL_URL)) or {}
        filter_ = dict(model.get("filter") or {})

        rows: list[dict] = []
        page = 1
        while True:
            body = {
                "pageInfo": json.dumps(
                    {"page": page, "pageSize": PAGE_SIZE, "sort": "number", "order": "asc"}
                ),
                "filter": json.dumps(filter_),
            }
            payload = self._unwrap(self._request("POST", PAGED_URL, data=body)) or {}
            batch = payload.get("rows") or []
            total = payload.get("total") or 0
            rows.extend(batch)
            if progress:
                progress(len(rows), total)
            if not batch or len(rows) >= total:
                break
            page += 1

        products, prices, duplicates = parse_rows(rows)
        return Snapshot(
            source=self.name,
            filter_=filter_,
            raw_rows=rows,
            products=products,
            prices=prices,
            duplicate_skus=duplicates,
        )

    def operator_names(self, product_id: str) -> dict[str, str]:
        """{operatorId: name} for one product's tier prices.

        The list leaves `operatorName` blank; the price popup's GET fills it.
        """
        payload = self._unwrap(
            self._request("GET", PRICE_DETAIL_URL, params={"productId": product_id})
        ) or {}
        names: dict[str, str] = {}
        for price in (payload.get("product") or {}).get("prices") or []:
            if price.get("operatorId") and price.get("operatorName"):
                names[price["operatorId"]] = price["operatorName"]
        return names
