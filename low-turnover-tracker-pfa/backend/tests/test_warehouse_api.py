import httpx
import pytest
import respx

from app.services import warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


@respx.mock
async def test_fetch_stock_data_returns_data_list():
    respx.post(INV).mock(return_value=httpx.Response(200, json={
        "success": True, "errorCode": "", "message": "",
        "data": [{"sku": "48261", "usStock": {"ethelCurrentStock": 10},
                  "originStock": {"pendingTransferStock": 5}, "skuNotExist": False,
                  "lastUpdated": "2026-08-29T07:45:55.048+08:00"}],
    }))
    out = await warehouse_api.fetch_stock_data(["48261"])
    assert out[0]["sku"] == "48261"
    sent = respx.calls.last.request
    assert sent.headers["authorization"] == "yunshu-api testtoken"


@respx.mock
async def test_fetch_cost_data_returns_data_list():
    respx.post(COST).mock(return_value=httpx.Response(200, json={
        "success": True, "errorCode": "", "message": "",
        "data": [{"sku": "10810",
                  "cost": {"msLandingCost": 0.5538, "mtLandingCost": 0.5825, "originFobCost": 0.448},
                  "currency": "USD", "skuNotExist": False,
                  "lastUpdated": "2026-08-29T07:45:47.182+08:00"}],
    }))
    out = await warehouse_api.fetch_cost_data(["10810"])
    assert out[0]["cost"]["msLandingCost"] == 0.5538


@respx.mock
async def test_api_error_raises():
    respx.post(COST).mock(return_value=httpx.Response(200, json={
        "success": False, "errorCode": "BAD", "message": "nope", "data": []}))
    with pytest.raises(warehouse_api.WarehouseAPIError):
        await warehouse_api.fetch_cost_data(["x"])


async def test_missing_auth_raises(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", None)
    with pytest.raises(warehouse_api.WarehouseAPIError):
        await warehouse_api.fetch_stock_data(["x"])


@respx.mock
async def test_post_sends_sku_list_as_json_body():
    route = respx.post(INV).mock(return_value=httpx.Response(200, json={
        "success": True, "errorCode": "", "message": "", "data": []}))
    await warehouse_api.fetch_stock_data(["48261", "10810"])
    import json
    body = json.loads(route.calls.last.request.content)
    assert body == {"skuList": ["48261", "10810"]}
