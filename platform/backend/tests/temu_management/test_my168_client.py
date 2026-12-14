"""The my168 client's calls for the shipping tool."""

import json

import httpx
import pytest

from pfa_tools.integrations.my168 import client as client_mod
from pfa_tools.integrations.my168.auth import Session
from pfa_tools.integrations.my168.client import My168Client, My168Error


def _client(answers: list[dict]) -> tuple[My168Client, list]:
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answers[min(len(seen), len(answers)) - 1])

    c = My168Client(Session(token="t" * 50, area="a"))
    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    return c, seen


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(client_mod.time, "sleep", lambda s: None)


def test_lookup_retries_an_odd_error_then_answers():
    c, seen = _client([{"success": False, "errorCode": 258}, {"id": "x", "items": []}])
    assert c.product_by_number("A50FA-A") == {"id": "x", "items": []}
    assert len(seen) == 2


def test_lookup_does_not_retry_a_login_error():
    c, seen = _client([{"success": False, "errorCode": 1004}])
    with pytest.raises(My168Error):
        c.order_by_number("PO-1")
    assert len(seen) == 1


def test_lookup_gives_up_after_three_tries():
    c, seen = _client([{"success": False, "errorCode": 258}])
    with pytest.raises(My168Error):
        c.product_by_number("A50FA-A")
    assert len(seen) == 3


def test_writes_unwrap_value_and_are_sent_once():
    c, seen = _client([{"success": True, "value": {"failFileUrl": ""}, "message": ""}])
    assert c.import_orders(b"xlsx") == {"failFileUrl": ""}
    assert len(seen) == 1 and b'name="file"; filename="orders.xlsx"' in seen[0].content


def test_waybills_go_to_the_waybill_host_with_every_pdf():
    c, seen = _client([{"success": True, "value": None}])
    c.import_waybills("cust-1", [("a.pdf", b"%PDF-a"), ("b.pdf", b"%PDF-b")])
    req = seen[0]
    assert str(req.url) == client_mod.WAYBILL_IMPORT
    assert req.content.count(b'name="files"') == 2
    assert json.dumps({"customerId": "cust-1"}).encode() in req.content


def test_confirm_sends_the_order_ids():
    c, seen = _client([{"success": True, "value": []}])
    c.confirm_orders(["o1", "o2"])
    assert json.dumps({"onlineOrderIds": ["o1", "o2"]}).encode() in seen[0].content


def _raw_client(body: bytes) -> tuple[My168Client, list]:
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    c = My168Client(Session(token="t" * 50, area="a"))
    c._client = httpx.Client(transport=httpx.MockTransport(handler), headers=c._client.headers)
    return c, seen


def test_order_template_is_a_signed_get():
    c, seen = _raw_client(b"PK\x03\x04template")
    assert c.order_template().startswith(b"PK")
    req = seen[0]
    assert req.method == "GET" and str(req.url).startswith(client_mod.ORDER_TEMPLATE)
    assert req.url.params["ide"] == "t" * 50 and req.url.params["area"] == "a"


def test_order_template_that_is_not_an_xlsx_is_refused():
    c, _ = _raw_client(b'{"success": true}')
    with pytest.raises(My168Error):
        c.order_template()
