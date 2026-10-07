"""Paths and endpoint constants.

The endpoints were read out of the portal's own JS bundle (the
`/product/manage` page and its sale-price popup) and confirmed against live
responses; see README.md "How this talks to biz.pfa.com".
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
OUT_DIR = BASE_DIR / "out"
DB_PATH = DATA_DIR / "prices.db"

LOGIN_URL = "https://biz.pfa.com/login"
BIZ_HOST = "https://bizserv.pfa.com"

# The product list page: its model carries the default filter, the paged
# endpoint returns one row per product with a `prices` array (one entry per
# customer category).
MODEL_URL = f"{BIZ_HOST}/Products/ProductManage"
PAGED_URL = f"{BIZ_HOST}/Products/ProductPaged"

# The popup behind the list's sale-price cell. Only used to resolve who changed
# a price: the list rows carry `operatorId` but leave `operatorName` empty.
PRICE_DETAIL_URL = f"{BIZ_HOST}/Products/ProductSalePriceSave"

# identityUtils sends these on every request.
SERVICE = "YWGFX"
LANG_EN = "83713766-C9E0-4B3C-BD6D-0808836ADC45_en"

# localStorage key holding the identity token after a successful login.
IDENTITY_KEY = "ide"

PAGE_SIZE = 500
LOGIN_TIMEOUT_SECONDS = 300

# enums.customerCategoryType in the portal bundle. The bundle calls 3
# "important"; the API's own display name for it is "Import".
TIER_RETAIL = 1
TIER_WHOLESALE = 2
TIER_IMPORT = 3
TIER_NAMES = {TIER_RETAIL: "零售", TIER_WHOLESALE: "批发", TIER_IMPORT: "进口"}

# What counts as a price change worth reporting. Every tier and every price
# field is archived regardless; widening the alert is a change to these two.
WATCH_TIER = TIER_WHOLESALE
WATCH_FIELD = "case_price"

# On the very first run there is nothing to diff against, so the report lists
# prices whose own updateTime falls within this many days instead.
BASELINE_RECENT_DAYS = 30
