"""HTTP clients for the PFA warehouse inventory and cost APIs.

Both share one 'yunshu-api <token>' Authorization header (WAREHOUSE_API_AUTH,
from backend/.env). This module does HTTP only — no DB, no business logic.
"""

from typing import Optional

import httpx

from app.config import (
    WAREHOUSE_API_AUTH,
    WAREHOUSE_COST_URL,
    WAREHOUSE_INVENTORY_URL,
)


class WarehouseAPIError(Exception):
    pass


async def _post(url: str, sku_list: Optional[list[str]]) -> list[dict]:
    if not WAREHOUSE_API_AUTH:
        raise WarehouseAPIError("WAREHOUSE_API_AUTH is not configured (set it in backend/.env)")
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            url,
            headers={"Authorization": WAREHOUSE_API_AUTH},
            json={"skuList": sku_list or []},
        )
        resp.raise_for_status()
        payload = resp.json()
    if not payload.get("success"):
        raise WarehouseAPIError(
            f"{payload.get('errorCode', 'UNKNOWN_ERROR')}: {payload.get('message', '')}"
        )
    return payload.get("data", [])


async def fetch_stock_data(sku_list: Optional[list[str]] = None) -> list[dict]:
    return await _post(WAREHOUSE_INVENTORY_URL, sku_list)


async def fetch_cost_data(sku_list: Optional[list[str]] = None) -> list[dict]:
    return await _post(WAREHOUSE_COST_URL, sku_list)
