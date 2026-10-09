"""Request shaping and error handling, without touching the network."""

import json

import httpx
import pytest

from pfa_tools.tools.restock.client import PfaApiError, RestockClient
from pfa_tools.tools.restock.config import IDENTITY_KEY, SERVICE


def _client_with(handler) -> RestockClient:
    client = RestockClient(token="test-token")
    client._client = httpx.Client(
        transport=httpx.MockTransport(handler),
        headers=client._client.headers,
    )
    return client


def test_identity_headers_are_sent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={"rows": [], "total": 0})

    with _client_with(handler) as client:
        client.fetch_page(filter_={})

    assert seen[IDENTITY_KEY] == "test-token"
    assert seen["service"] == SERVICE
    assert "offset_hours" in seen


def test_page_info_and_filter_are_posted_as_json_strings():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = dict(
            pair.split("=", 1) for pair in request.content.decode().split("&")
        )
        return httpx.Response(200, json={"rows": [], "total": 0})

    with _client_with(handler) as client:
        client.fetch_page(page=2, page_size=50, filter_={"containWaitAudit": True})

    from urllib.parse import unquote_plus

    page_info = json.loads(unquote_plus(seen["body"]["pageInfo"]))
    assert page_info == {
        "page": 2,
        "pageSize": 50,
        "sort": "quantitySalePast7",
        "order": "desc",
    }
    assert json.loads(unquote_plus(seen["body"]["filter"])) == {
        "containWaitAudit": True
    }


def test_stale_token_is_reported_as_an_auth_error():
    """The API answers HTTP 200 with an error envelope, so the body has to be
    inspected rather than trusting the status code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": False,
                "message": "登录失效或未登录",
                "errorCode": 1004,
            },
        )

    with _client_with(handler) as client:
        with pytest.raises(PfaApiError) as excinfo:
            client.fetch_page(filter_={})

    assert excinfo.value.error_code == 1004
    assert excinfo.value.is_auth_error


def test_error_envelope_is_read_even_on_http_500():
    """The server returns 500 *with* an error envelope for a bad filter or a
    stale token. Judging the status code first would turn a readable message
    into a bare HTTPStatusError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={
                "success": False,
                "message": "Login failed or not logged in",
                "errorCode": 1004,
            },
        )

    with _client_with(handler) as client:
        with pytest.raises(PfaApiError) as excinfo:
            client.fetch_page(filter_={})

    assert excinfo.value.is_auth_error


def test_http_error_without_an_envelope_still_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>bad gateway</html>")

    with _client_with(handler) as client:
        with pytest.raises(httpx.HTTPStatusError):
            client.fetch_page(filter_={})


def test_other_failures_are_not_treated_as_auth_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": False,
                "message": "Incorrect syntax near '@StockWarehouseIds'.",
                "errorCode": 1000,
            },
        )

    with _client_with(handler) as client:
        with pytest.raises(PfaApiError) as excinfo:
            client.fetch_page(filter_={})

    assert not excinfo.value.is_auth_error


def test_base_filter_comes_from_the_server_model():
    """The query needs stockWarehouseIds/shippingWarehouseIds populated or the
    server builds malformed SQL and answers 500, so the filter is taken from
    the page model rather than invented here."""
    model = {
        "filter": {
            "containWaitAudit": True,
            "stockWarehouseIds": ["a", "b"],
            "existingSales": True,
        },
        "warehouses": [{"key": "a", "name": "NJ(Ethel)"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=model)

    with _client_with(handler) as client:
        assert client.base_filter()["stockWarehouseIds"] == ["a", "b"]
        assert client.base_filter(existingSales=None)["existingSales"] is None
        assert client.warehouse_names() == {"a": "NJ(Ethel)"}


def test_fetch_all_pages_until_exhausted():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        from urllib.parse import unquote_plus

        body = dict(
            pair.split("=", 1) for pair in request.content.decode().split("&")
        )
        page = json.loads(unquote_plus(body["pageInfo"]))["page"]
        calls.append(page)
        rows = [{"productNumber": f"p{page}-{i}"} for i in range(2)]
        return httpx.Response(200, json={"rows": rows, "total": 5})

    with _client_with(handler) as client:
        rows = client.fetch_all(page_size=2, filter_={})

    assert calls == [1, 2, 3]
    assert len(rows) == 6


def test_a_transient_timeout_is_retried_and_can_still_succeed(monkeypatch):
    """A full-catalog pull can be slow, not hung — one dropped read should not
    surface as a crash if a retry gets a real answer."""
    import pfa_tools.tools.restock.client as client_module

    monkeypatch.setattr(client_module, "_RETRY_BACKOFF_SECONDS", 0)

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < client_module._MAX_ATTEMPTS:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"rows": [], "total": 0})

    with _client_with(handler) as client:
        rows, total = client.fetch_page(filter_={})

    assert rows == []
    assert total == 0
    assert calls["n"] == client_module._MAX_ATTEMPTS


def test_a_persistent_timeout_is_raised_after_the_retries_are_exhausted(monkeypatch):
    import pfa_tools.tools.restock.client as client_module

    monkeypatch.setattr(client_module, "_RETRY_BACKOFF_SECONDS", 0)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with _client_with(handler) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.fetch_page(filter_={})
