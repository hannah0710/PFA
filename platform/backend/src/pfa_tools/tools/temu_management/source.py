"""Pulling stock from biz.pfa.com's sales & restock analysis report
(https://biz.pfa.com/online-statistics/sales-restock-analysis).

Same endpoints as the restock tool (see tools/restock/README.md, "How this
talks to biz.pfa.com"): the page model's default filter, with `number` set to
one catalog SKU and `existingSales` off — most Temu SKUs have no sales yet and
the default filter hides those. One query per SKU, `concurrency` at a time.

A report row is one retail product (`DBW550GE-A`); its `sums` are one entry per
warehouse, each carrying the wholesale number (`DBW550GE`) the catalog uses.
A row belongs to a catalog SKU when a warehouse entry's number is the SKU, or
the retail SKU is the SKU itself or `<SKU>-…`.
"""

from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.client import PfaApiError, PfaClient
from pfa_tools.integrations.pfa.endpoints import BIZ_HOST

PAGED_URL = f"{BIZ_HOST}/OnlineStatisticses/OnlineSalesRestockAnalysisPaged"
MODEL_URL = f"{BIZ_HOST}/OnlineStatisticses/OnlineSalesRestockAnalysisManage"

Progress = Callable[..., None]


def _noop(*_a, **_k) -> None:
    pass


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def belongs(row: dict, sku: str) -> bool:
    sku = sku.upper()
    retail = str(row.get("productNumber") or "").upper()
    if retail == sku or retail.startswith(sku + "-"):
        return True
    return any(str(s.get("number") or "").upper() == sku for s in row.get("sums") or [])


def stock_rows(sku: str, row: dict) -> list[dict]:
    """A report row's warehouses, in the store's `stock` shape (pieces).

    Pending-approval locks count as locked, as the report shows them with
    containWaitAudit on.
    """
    out = []
    for s in row.get("sums") or []:
        out.append({
            "sku": sku,
            "retail_sku": str(row.get("productNumber") or ""),
            "warehouse": str(s.get("warehouseName") or "?"),
            "retail_on_hand": _num(s.get("quantityAvailable")),
            "retail_booking_incoming": _num(s.get("quantityBookingWaitReceive")),
            "retail_transfer_incoming": _num(s.get("quantityTransferWaitReceive")),
            # (sic) the API's own spelling
            "wholesale_on_hand": _num(s.get("quantityWholesaleAvaialble")),
            "wholesale_incoming": _num(s.get("quantityWholesaleExpected")),
            "wholesale_locked": sum(_num(s.get(k)) for k in (
                "quantityOwnOrderLock", "quantityOwnWaitAuditOrderLock",
                "quantityTransferOrderLock", "quantityTransferWaitAuditOrderLock")),
            "wholesale_locked_expected": _num(s.get("quantityWholesaleLockedExpected"))
            + _num(s.get("quantityWholesaleWaitAuditLockedExpected")),
        })
    return out


def sales_row(sku: str, row: dict) -> dict:
    return {
        "sku": sku,
        "retail_sku": str(row.get("productNumber") or ""),
        "product_name": str(row.get("productEnglishName") or row.get("productName") or ""),
        "case_rate": int(_num(row.get("caseRate"))) or None,
        "sale_7": _num(row.get("quantitySalePast7")),
        "sale_30": _num(row.get("quantitySalePast30")),
        "avg_7": _num(row.get("quantitySaleAveragePast7")),
        "avg_30": _num(row.get("quantitySaleAveragePast30")),
    }


def fetch(skus: list[str], concurrency: int = 6, progress: Optional[Progress] = None) -> dict:
    """Log in if needed and read every SKU's report rows.

    Returns {"stock": [...], "sales": [...], "found": n, "missing": [...],
    "requests": n}.
    """
    progress = progress or _noop
    progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    try:
        with PfaClient(token, concurrency=concurrency) as client:
            base = {**client.default_filter(MODEL_URL), "existingSales": False, "precise": False}
            label = tr("读取库存", "Reading stock")

            def one(sku: str) -> list[dict]:
                rows = client.paged(PAGED_URL, {**base, "number": sku}, sort="quantitySalePast7",
                                    order="desc", page_size=50, max_pages=4)
                return [r for r in rows if belongs(r, sku)]

            progress(label, 0, len(skus))
            results = client.map(one, skus, progress=lambda d, t: progress(label, d, t))
            missing = [sku for sku, rows in zip(skus, results) if not rows]
            if len(missing) > len(skus) / 2:
                # The SKU search found less than half: read the whole report
                # once and match here instead of trusting the server's search.
                progress(tr("逐个查找没找到，改为读取整张报表", "Per-SKU search came back short; reading the whole report"))
                every = client.paged(PAGED_URL, base, sort="quantitySalePast7", order="desc", page_size=500)
                for i, sku in enumerate(skus):
                    if not results[i]:
                        results[i] = [r for r in every if belongs(r, sku)]
            requests = client.requests
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新拉取（会再弹出登录窗口）。",
                                  "The login expired; pull again (the login window opens again).")) from exc
        raise

    stock: list[dict] = []
    sales: list[dict] = []
    missing: list[str] = []
    for sku, rows in zip(skus, results):
        if not rows:
            missing.append(sku)
        for row in rows:
            stock.extend(stock_rows(sku, row))
            sales.append(sales_row(sku, row))
    return {"stock": stock, "sales": sales, "found": len(skus) - len(missing), "missing": missing,
            "requests": requests}
