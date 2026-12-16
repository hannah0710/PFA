from datetime import date

import httpx
import pytest
import respx
from sqlmodel import select

from app.models import ImportLog, Product, StockSnapshot
from app.services import snapshot_service, warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


def _inv(*skus):
    return {"success": True, "errorCode": "", "message": "", "data": [
        {"sku": s, "usStock": {"ethelCurrentStock": 100, "hellerCurrentStock": 0,
                               "vernonCurrentStock": 20, "ethelExpectedStock": 0,
                               "hellerExpectedStock": 0, "vernonExpectedStock": 5},
         "originStock": {"pendingTransferStock": 30, "inProductionStock": 0},
         "skuNotExist": False, "lastUpdated": "2026-08-29T07:45:55.048+08:00"}
        for s in skus]}


def _cost(*skus):
    return {"success": True, "errorCode": "", "message": "", "data": [
        {"sku": s, "cost": {"msLandingCost": 2.0, "mtLandingCost": 3.0, "originFobCost": 1.5},
         "currency": "USD", "skuNotExist": False,
         "lastUpdated": "2026-08-29T07:45:47.182+08:00"}
        for s in skus]}


@respx.mock
async def test_import_creates_snapshot_and_sets_cost_from_cost_api(session):
    session.add(Product(sku="48261", origin_country="越南"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))

    result = await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])

    assert result["products_imported"] == 1
    prod = (await session.execute(select(Product).where(Product.sku == "48261"))).scalars().one()
    assert prod.us_landing_cost == 2.0        # msLandingCost
    assert prod.china_fob_cost == 1.5         # originFobCost
    snap = (await session.execute(select(StockSnapshot))).scalars().one()
    assert snap.source == "warehouse_api"
    assert snap.snapshot_date == date.today()
    assert snap.us_stock == 120               # 100 + 0 + 20
    assert snap.china_stock == 30             # 30 + 0
    assert snap.us_stock_value == 240.0       # 120 * 2.0
    assert snap.china_stock_value == 45.0     # 30 * 1.5
    assert snap.ethel_current_stock == 100 and snap.vernon_expected_stock == 5
    assert (await session.execute(select(ImportLog))).scalars().one().source == "warehouse_api"


@respx.mock
async def test_import_is_idempotent_per_day(session):
    session.add(Product(sku="48261"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    snaps = (await session.execute(select(StockSnapshot))).scalars().all()
    assert len(snaps) == 1


@respx.mock
async def test_sku_not_found_is_reported_not_fatal(session):
    session.add(Product(sku="48261"))
    await session.commit()
    inv = _inv("48261")
    inv["data"].append({"sku": "NOPE", "skuNotExist": True})
    respx.post(INV).mock(return_value=httpx.Response(200, json=inv))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))
    result = await snapshot_service.import_from_warehouse_api(session, sku_list=["48261", "NOPE"])
    assert result["skus_not_found"] == ["NOPE"]
    assert result["status"] == "partial_success"


@respx.mock
async def test_missing_cost_leaves_value_null(session):
    session.add(Product(sku="48261"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json={"success": True, "data": []}))
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    snap = (await session.execute(select(StockSnapshot))).scalars().one()
    assert snap.us_stock == 120
    assert snap.us_stock_value is None and snap.china_stock_value is None
