"""Paths and endpoint constants.

The endpoints and header names were read out of the portal's own JS bundle
(`https://biz.pfa.com/assets/SalesRestockAnalysis-B2NAk75-.js` and the main
`index-*.js`); see README.md "How this talks to biz.pfa.com".
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
OUT_DIR = BASE_DIR / "out"

# The SPA derives its API hosts from the page host: `bizserv.<domain>` for the
# business service, `baseserv.<domain>` for login. Hardcoded here for pfa.com.
LOGIN_URL = "https://biz.pfa.com/login"
BIZ_HOST = "https://bizserv.pfa.com"

PAGED_URL = f"{BIZ_HOST}/OnlineStatisticses/OnlineSalesRestockAnalysisPaged"
MODEL_URL = f"{BIZ_HOST}/OnlineStatisticses/OnlineSalesRestockAnalysisManage"

# Incoming-shipment detail behind the report's "Wholesale Expected Qty" cell.
# It carries the delivery dates the restock report itself has no field for.
ARRIVALS_MODEL_URL = f"{BIZ_HOST}/Orders/OnlineExpectedAvailableSubSelectView"
ARRIVALS_PAGED_URL = f"{BIZ_HOST}/Orders/OnlineExpectedAvailableSubPaged"

# Product master (biz.pfa.com/product/manage). The restock report has no
# origin, so cross-region transfer rules read it from here.
PRODUCTS_MODEL_URL = f"{BIZ_HOST}/Products/ProductManage"
PRODUCTS_PAGED_URL = f"{BIZ_HOST}/Products/ProductPaged"

# Sale stock (biz.pfa.com/stock/sale-stock-manage) and the order list behind
# its locked / uncommitted numbers — where unconfirmed wholesale orders come
# from for release rule 2a.
SALE_STOCK_MODEL_URL = f"{BIZ_HOST}/Stocks/SaleStockManage"
SALE_STOCK_PAGED_URL = f"{BIZ_HOST}/Stocks/SaleStockPaged"
ORDER_LOCK_MODEL_URL = f"{BIZ_HOST}/Stocks/StockSelectView"
ORDER_LOCK_PAGED_URL = f"{BIZ_HOST}/Orders/OrderLockPaged"
CUSTOMER_SELECTOR_URL = f"{BIZ_HOST}/Customers/CustomerSelector"
CUSTOMER_SELECTOR_PAGED_URL = f"{BIZ_HOST}/Customers/CustomerSelectorPaged"

#: Order status "Wait Auditing" — a customer order not yet confirmed, so
#: nothing is locked for it. (Confirmed 16, Preparing 20, Abnormal 17.)
ORDER_STATUS_WAIT_AUDITING = 10

#: DC Temu — the e-commerce drop-ship customer. Its orders are e-commerce
#: demand, not wholesale, so they never justify releasing e-commerce locks.
DC_TEMU_CUSTOMER_CODE = "026691"

#: Sale-stock warehouse name → this tool's region. Onderdonk (NY) holds no
#: e-commerce stock this tool manages, so its orders aren't counted.
ORDER_WAREHOUSE_REGION = {"Ethel": "NJ", "Heller": "NJ", "Vernon 2640": "CA"}

ORDER_DETAILS_URL = f"{BIZ_HOST}/Orders/OrderDetails"

#: An unconfirmed order whose expected ship date passed more than this many
#: days ago is treated as dead — it isn't going to be confirmed.
ORDER_MAX_OVERDUE_DAYS = 14

#: An order line priced (after discounts) under this share of the product's
#: unit price isn't real wholesale demand worth releasing e-commerce stock for.
ORDER_MIN_PRICE_SHARE = 0.90

# identityUtils sends these on every request. `service` identifies the app,
# `lang` the display language (the id is theirs, from langUtils.locals.en).
SERVICE = "YWGFX"
LANG_EN = "83713766-C9E0-4B3C-BD6D-0808836ADC45_en"

# localStorage key holding the identity token after a successful login.
IDENTITY_KEY = "ide"

# Sort field for "top sellers" — last 7 days piece qty, server-sortable.
SORT_FIELD = "quantitySalePast7"

DEFAULT_PAGE_SIZE = 500
LOGIN_TIMEOUT_SECONDS = 300
