"""HTTP client for biz.pfa.com's business service.

Errors come back as `{success: false, errorCode, message}` — sometimes with
HTTP 200, sometimes 500 — so every response is unwrapped before its status is
judged. Paged reports must be queried with the filter their SelectView /
Manage returns, with only the needed fields overridden: a filter built from
scratch answers 500 or nothing.

Thread-safe (one httpx.Client), so a tool can fan requests out over a small
pool — `map` below.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional, TypeVar

import httpx

from pfa_tools.integrations.pfa.endpoints import IDENTITY_KEY, LANG_EN, SERVICE

ERROR_LOGIN_EXPIRED = 1003
ERROR_UNLOGIN = 1004
ERROR_UNAUTHORIZED = 1005
AUTH_ERRORS = {ERROR_LOGIN_EXPIRED, ERROR_UNLOGIN, ERROR_UNAUTHORIZED}

_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 3.0
_RETRYABLE = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError)

T = TypeVar("T")
R = TypeVar("R")


class PfaApiError(RuntimeError):
    def __init__(self, error_code: Optional[int], message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(f"{error_code}: {message}")

    @property
    def is_auth_error(self) -> bool:
        return self.error_code in AUTH_ERRORS


def _offset_hours() -> int:
    offset = datetime.now(timezone.utc).astimezone().utcoffset()
    return int(offset.total_seconds() // 3600) if offset else 0


class PfaClient:
    def __init__(self, token: str, timeout: float = 120.0, concurrency: int = 6, service: str = SERVICE):
        self.concurrency = max(1, concurrency)
        self.requests = 0
        self._client = httpx.Client(
            timeout=timeout,
            headers={
                IDENTITY_KEY: token,
                "service": service,
                "lang": LANG_EN,
                "offset_hours": str(_offset_hours()),
            },
            limits=httpx.Limits(max_connections=self.concurrency + 2),
        )
        self._models: dict[str, dict] = {}

    def __enter__(self) -> "PfaClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self._client.close()

    # --- plumbing -----------------------------------------------------------

    def _request(self, method: str, url: str, **kwargs) -> Any:
        last: Optional[Exception] = None
        for attempt in range(_MAX_ATTEMPTS):
            try:
                response = self._client.request(method, url, **kwargs)
                self.requests += 1
                return self._unwrap(response)
            except _RETRYABLE as exc:
                last = exc
                if attempt < _MAX_ATTEMPTS - 1:
                    time.sleep(_RETRY_BACKOFF_SECONDS * (attempt + 1))
        assert last is not None
        raise last

    @staticmethod
    def _unwrap(response: httpx.Response) -> Any:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("success") is False:
            raise PfaApiError(payload.get("errorCode"), payload.get("message", ""))
        response.raise_for_status()
        return payload

    def get(self, url: str, **params) -> Any:
        return self._request("GET", url, params=params or None)

    def post(self, url: str, **data) -> Any:
        """A form POST, the way the portal's httpClient.post sends {id: …}."""
        return self._request("POST", url, data=data or None)

    # --- paged reports --------------------------------------------------------

    def model(self, url: str, **params) -> dict:
        """A Manage / SelectView response (default filter + lists), cached per
        url and params for the life of the client."""
        key = url + "?" + json.dumps(params, sort_keys=True)
        if key not in self._models:
            self._models[key] = self.get(url, **params) or {}
        return self._models[key]

    def default_filter(self, model_url: str, **params) -> dict:
        return dict(self.model(model_url, **params).get("filter") or {})

    def paged(
        self,
        paged_url: str,
        filter_: dict,
        *,
        sort: str,
        order: str = "asc",
        page_size: int = 200,
        max_pages: int = 500,
    ) -> list[dict]:
        """Every row of a paged report for this filter."""
        rows: list[dict] = []
        for page in range(1, max_pages + 1):
            body = {
                "pageInfo": json.dumps({"page": page, "pageSize": page_size, "sort": sort, "order": order}),
                "filter": json.dumps(filter_),
            }
            payload = self._request("POST", paged_url, data=body) or {}
            batch = payload.get("rows") or []
            rows.extend(batch)
            if not batch or len(rows) >= (payload.get("total") or 0):
                break
        return rows

    def map(
        self,
        fn: Callable[[T], R],
        items: Iterable[T],
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> list[R]:
        """fn over items on `concurrency` threads, results in input order.
        The first error (an expired login, say) stops the rest."""
        items = list(items)
        results: list[Optional[R]] = [None] * len(items)
        done = 0
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
            try:
                for future in as_completed(futures):
                    results[futures[future]] = future.result()
                    done += 1
                    if progress:
                        progress(done, len(items))
            except BaseException:
                for f in futures:
                    f.cancel()
                raise
        return results  # type: ignore[return-value]

