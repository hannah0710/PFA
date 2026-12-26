import httpx
import pytest
import respx
from httpx import ASGITransport

from app.database import get_session
from app.main import app
from app.models import Product
from app.services import warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    transport = ASGITransport(app=app)
    yield httpx.AsyncClient(transport=transport, base_url="http://test")
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


@respx.mock
async def test_summary_and_products_after_import(client, session):
    session.add_all([Product(sku="A", origin_country="中国"), Product(sku="B", origin_country="越南")])
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json={"success": True, "data": [
        {"sku": "A", "usStock": {"ethelCurrentStock": 10, "hellerCurrentStock": 0, "vernonCurrentStock": 0},
         "originStock": {"pendingTransferStock": 0, "inProductionStock": 0}, "skuNotExist": False,
         "lastUpdated": "2026-08-29T00:00:00+08:00"},
        {"sku": "B", "usStock": {"ethelCurrentStock": 4, "hellerCurrentStock": 0, "vernonCurrentStock": 0},
         "originStock": {"pendingTransferStock": 2, "inProductionStock": 0}, "skuNotExist": False,
         "lastUpdated": "2026-08-29T00:00:00+08:00"},
    ]}))
    respx.post(COST).mock(return_value=httpx.Response(200, json={"success": True, "data": [
        {"sku": "A", "cost": {"msLandingCost": 1.0, "mtLandingCost": 9, "originFobCost": 0.5}, "skuNotExist": False},
        {"sku": "B", "cost": {"msLandingCost": 2.0, "mtLandingCost": 9, "originFobCost": 1.0}, "skuNotExist": False},
    ]}))

    async with client:
        r = await client.post("/api/snapshots/import", json={"sku_list": ["A", "B"]})
        assert r.status_code == 200, r.text

        s = (await client.get("/api/metrics/summary")).json()
        assert s["total_skus"] == 2
        assert s["total_us_stock"] == 14
        assert s["total_us_value"] == 10 * 1.0 + 4 * 2.0
        assert s["total_china_value"] == 2 * 1.0

        prods = (await client.get("/api/products")).json()
        assert {p["sku"] for p in prods} == {"A", "B"}
        assert next(p for p in prods if p["sku"] == "A")["origin_country"] == "中国"

        g = (await client.get("/api/metrics/goal-progress")).json()
        assert g["target_value"] == 0.0 and g["value_reduction_pct"] == 0.0
