"""Fixed biz.pfa.com ids the tools need (companies, warehouses, customers)."""

CORP_MT = "2345d5ab-e63f-40e0-bf07-a5c44222754d"  # MY TRADING INC
CORP_MS = "06e4ce82-933e-490b-bd60-8598f8f27cd0"  # MY SALES LLC
CORP_NY = "81d27679-7c48-4bef-8166-65f09f1ca0f5"
#: Pfa Technology LLC — ships the overseas containers; transport orders are
#: listed under it (the default corp lists none of type Overseas).
CORP_PFA = "fc09dfd9-e642-4e53-96a5-a069308bcd07"
#: PFA.com — the B2B marketplace (its orders show corpName "PFA Technology LLC").
CORP_PFACOM = "d8a8dea7-6490-48be-8041-afd71038f9b1"

WAREHOUSE_VERNON = "e3632a02-9005-47e8-bced-6226d2b55905"  # Vernon 2640, MT's only warehouse
WAREHOUSE_ETHEL = "d0c92ec6-62cc-4398-9e0f-fc60b25060cf"  # MY SALES
WAREHOUSE_HELLER = "79bc7e2b-b997-45ca-a89a-e9be35873e57"  # MY SALES

#: Warehouses a tool can be pointed at: name → (warehouse id, owning corp id).
#: The NJ pair, checked 2026-11-10: every locked order there (MY SALES,
#: United Scents and PFA.com orders alike) lists under MY SALES; MY TRADING,
#: NY and United Scents list none. Names as the transport orders spell them.
WAREHOUSES = {
    "Vernon 2640": (WAREHOUSE_VERNON, CORP_MT),
    "Ethel": (WAREHOUSE_ETHEL, CORP_MS),
    "Heller": (WAREHOUSE_HELLER, CORP_MS),
}

#: Customers known by id, so exclusions don't depend on how a name is typed.
CUSTOMER_IDS = {
    "dc temu": "889ce4bd-f3d9-4aa1-98e0-9db5fe7518bb",
}
