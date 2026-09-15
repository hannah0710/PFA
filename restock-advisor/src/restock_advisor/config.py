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

# identityUtils sends these on every request. `service` identifies the app,
# `lang` the display language (the id is theirs, from langUtils.locals.en).
SERVICE = "YWGFX"
LANG_EN = "83713766-C9E0-4B3C-BD6D-0808836ADC45_en"

# localStorage key holding the identity token after a successful login.
IDENTITY_KEY = "ide"

# Sort field for "top sellers" — last 7 days piece qty, server-sortable.
SORT_FIELD = "quantitySalePast7"

DEFAULT_TOP_N = 200
DEFAULT_PAGE_SIZE = 500
LOGIN_TIMEOUT_SECONDS = 300
