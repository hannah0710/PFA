"""Client for the warehouse inventory API.

See IMPLEMENTATION_PLAN.md "Warehouse API Integration" for the request/response
contract. Auth token comes from the WAREHOUSE_API_AUTH env var (backend/.env),
never hardcoded here.
"""

from typing import Optional

import httpx

from app.config import WAREHOUSE_API_AUTH, WAREHOUSE_API_URL


class WarehouseAPIError(Exception):
    pass


async def fetch_stock_data(sku_list: Optional[list[str]] = None) -> list[dict]:
    if not WAREHOUSE_API_AUTH:
        raise WarehouseAPIError("WAREHOUSE_API_AUTH is not configured (set it in backend/.env)")

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            WAREHOUSE_API_URL,
            headers={"Authorization": WAREHOUSE_API_AUTH},
            json={"skuList": sku_list or []},
        )
        response.raise_for_status()
        payload = response.json()

    if not payload.get("success"):
        raise WarehouseAPIError(
            f"{payload.get('errorCode', 'UNKNOWN_ERROR')}: {payload.get('message', '')}"
        )

    return payload.get("data", [])
