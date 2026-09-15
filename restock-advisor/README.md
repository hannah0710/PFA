# Restock Advisor

Pulls the sales/restock analysis report from biz.pfa.com, normalizes the
per-warehouse stock, ranks by last-7-day sales, and writes a review workbook and
HTML report for the top sellers.

Replaces the manual loop of exporting to Excel and reading stock levels out of
cells that pack several warehouses into one string (`"NJ(Heller): 340\nCA: 272"`).

## Setup

```bash
make install
```

Then install the browser Playwright drives, if Chrome isn't already present:

```bash
.venv/bin/python -m playwright install chrome
```

## Use

```bash
./restock run                 # log in, pull, wash, write the run folder
./restock run --top 50        # a shorter list
./restock run --all           # fetch every matching product, not just the top N
./restock run --replay out/2026-09-13/raw   # re-wash a saved pull, no login
./restock dump-schema         # one raw API row, for checking the field mapping
```

A Chrome window opens on the login page. Type your username, password, and
verification code; the tool takes the session from there and closes the window.
Nothing about the session is written to disk — log in again on the next run.

Each run writes `out/<date>/`:

| File | What it is |
|---|---|
| `decisions.xlsx` | **Actions** (one row per recommended action), **Top Sellers** (the washed data, one column per warehouse per metric), **Run Info** (the manifest) |
| `report.html` | Review page with thumbnails; opens automatically |
| `raw/rows.json`, `raw/model.json` | The untouched API responses — replayable, and an audit trail |

## Why an attended login

`POST https://baseserv.pfa.com/Home/Login` requires an image verification code,
so this can never run unattended. That also keeps the code simple: there is no
token cache, no expiry probing, and no re-login path. If a token goes stale
mid-run the tool says so and you run it again.

## Why the API instead of the Excel export

The export carries only *approved* lock quantities. The grid also shows
pending-approval locks (the "contain wait audit" numbers, rendered in
parentheses), and the decisions need them — in a recent top-200 pull, 22
warehouse entries had pending locks the export would not have shown.

## How this talks to biz.pfa.com

The report page is a Vue SPA; these endpoints were read out of its own bundle
(`/assets/SalesRestockAnalysis-*.js` and `/assets/index-*.js`).

| Purpose | Endpoint (host `https://bizserv.pfa.com`) |
|---|---|
| Page model — default filter, warehouse/category/corp/customer lists | `GET /OnlineStatisticses/OnlineSalesRestockAnalysisManage` |
| Grid rows | `POST /OnlineStatisticses/OnlineSalesRestockAnalysisPaged` |

`Paged` takes a form body of two JSON strings:

- `pageInfo` — `{"page":1,"pageSize":200,"sort":"quantitySalePast7","order":"desc"}`.
  `quantitySalePast7` is server-sortable, so the top N is a single request.
- `filter` — **taken from the page model, not invented.** The query needs
  `stockWarehouseIds` and `shippingWarehouseIds` populated or the server builds
  malformed SQL and answers HTTP 500 (`Incorrect syntax near
  '@StockWarehouseIds'`). The model's own default filter has
  `containWaitAudit: true` and `existingSales: true`, which is also what the
  Excel export reflects.

Responses are HTTP 200 even on failure, carrying
`{"success": false, "errorCode": N}`. 1003/1004/1005 mean the session is stale.

Auth headers, set by the SPA's `identityUtils.setup()`: `ide` (the identity
token from `localStorage.ide`), `service: YWGFX`, `lang`, `offset_hours`.

### Verified field mapping

Checked against a live response on 2026-09-13. Per-warehouse values live in each
row's `sums` array.

| Report column | `sums` field | Pending-approval companion |
|---|---|---|
| Retail Saleable Qty | `quantityAvailable` | — |
| Retail Orders Awaiting Receipt | `quantityBookingWaitReceive` | — |
| E-commerce Transfer Awaiting Receipt | `quantityTransferWaitReceive` | — |
| Wholesale Locked Stock - Local WH | `quantityOwnOrderLock` | `quantityOwnWaitAuditOrderLock` |
| Wholesale Locked Stock - Transfer | `quantityTransferOrderLock` | `quantityTransferWaitAuditOrderLock` |
| Wholesale Locked Expected Qty | `quantityWholesaleLockedExpected` | `quantityWholesaleWaitAuditLockedExpected` |
| Wholesale Saleable Qty | `quantityWholesaleAvaialble` *(their typo)* | — |
| Wholesale Expected Qty | `quantityWholesaleExpected` | — |

**Row-level fields are not totals.** On `RE89212-A` the row reports
`quantityWholesaleLockedExpected: 0` while its warehouses hold 12,720 at
NJ(Ethel) and 16,824 at CA — and the Excel export agrees with the warehouses.
Most row-level fields *do* agree with their warehouse sums, which is what makes
this worth guarding: a spot-check on one column would miss it. Every total in
`wash.py` is computed from `sums`.

Warehouse names are discovered from the data, never hardcoded. Today they are
`NJ(Ethel)`, `NJ(Heller)`, `CA`, `CAD`.

## Decision rules

`src/restock_advisor/rules/` holds the engine, the `Rule` protocol, and the
playbook rules. A rule implements:

```python
def evaluate(self, product: ProductRow, context: RuleContext) -> list[Decision] | None
```

and is registered in `rules/__init__.py`. `rule_id` lands next to each decision
in the output, so keep it traceable to the playbook section it came from.

### R1 — retail cover shortfall

Retail demand splits NJ 70% / CA 30%. Each retail warehouse must hold enough to
cover its own share of demand for a set number of days, measured against average
daily sales over the last 7 days.

| Warehouse | Required days | Share of demand |
|---|---|---|
| NJ(Heller) | 14 | 70% |
| CA | 10 | 30% |

Retail is replenished by moving **locked wholesale stock** into the retail pool,
so the shortfall is the demand and locked stock is the supply. Each destination
draws on its sources in order, shortest move first:

| Destination | Sources, in order |
|---|---|
| NJ(Heller) | NJ(Heller), then NJ(Ethel) |
| CA | CA |

Heller→Heller is a shorter move than Ethel→Heller, so Heller's own pool goes
first and Ethel supplies the remainder. CA feeds itself — NJ→CA isn't the short
hop this priority is about. Each source used becomes its own action row, with
**From WH** naming it.

```
daily_demand = share × avg_daily_7d
required     = required_days × daily_demand
available    = retail saleable + retail awaiting receipt + transfer awaiting receipt
shortfall    = required − available              → a gap when positive
need_cases   = ceil(shortfall / case_pack)

remaining = need_cases
for source in destination.sources:              # shortest move first
    take = min(floor(locked_at_source / case_pack), remaining)
    if take > 0: allocate(source, take); remaining -= take
    if remaining == 0: break

if total cases allocated < 10:  no action at all for this shortfall
else:                           one action row per source used
```

Points the rule is deliberate about:

- **Heller only for NJ.** Ethel is a bulk warehouse; goods have to physically sit
  in Heller to serve e-commerce orders, so stock at Ethel never closes a Heller
  gap. The 70% is NJ's share of *demand*, not of the warehouses. (Ethel holds no
  retail saleable stock today in any case.)
- **Incoming counts as available.** Stock already awaiting receipt at that
  warehouse — whether a retail order or an e-commerce transfer — is on its way,
  so a product with stock arriving isn't short.
- **Locked means approved.** Pending-approval locks can't be moved yet, so they
  don't count toward what a transfer may draw on.
- **Rounding goes both ways.** The gap rounds *up* to a whole case; what a pool
  can supply rounds *down*, so every movement is whole cases and never exceeds
  what's locked there.
- **Moves under 10 cases are dropped** — they cost more to execute than they
  return. The floor is judged on the *whole need*, not each movement: a 12-case
  need split 6 from Heller and 6 from Ethel survives as two rows, while a 9-case
  single movement doesn't. `MIN_TRANSFER_CASES` in `rules/retail_cover.py`.
- **Shortfalls that can't be served are dropped** from the Actions sheet, which
  carries only movements worth executing. The run reports how many were skipped
  and why — `blocked_summary()` in `rules/retail_cover.py`, on the CLI summary
  line and in the Run Info sheet. "Nothing locked" is a sourcing problem;
  "below the 10-case minimum" is a deliberate skip, so they're counted apart.
  `RetailCoverRule.assess()` exposes the skipped ones for inspection.

Because a need can split across two sources, `Decision.details` mixes scopes:
`shortfall`, `unfilled` and `need_cases` describe the need and repeat across a
split's rows, while `source_available` belongs to that row's own source. Summing
the Unfilled column would double-count a split need.

Targets live in `DEFAULT_TARGETS` in `rules/retail_cover.py`. Constructing the
rule with shares that don't sum to 1.0 raises, rather than silently misstating
every requirement.

### R2 — e-commerce lock cover

Rule 1 moves stock that is already locked. R2 asks the prior question: is enough
locked at all? The target is a **2-month (60-day) supply**, against the same
7-day sales average and the same NJ 70% / CA 30% demand split.

```
coverage = retail saleable + retail awaiting receipt + transfer awaiting receipt
         + all six lock buckets (local / transfer / expected, each approved and pending)
           ... summed across the region's warehouses

required   = 60 × share × avg_daily_7d
gap        = required − coverage
cover_days = coverage / (share × avg_daily_7d)
```

| Region | Share | Warehouses (coverage pooled; locks placed in this order) |
|---|---|---|
| NJ | 70% | NJ(Heller), then NJ(Ethel) |
| CA | 30% | CA |

Coverage counts **pending locks**, where rule 1 refuses to move them — an
unapproved lock can't be actioned, but the stock behind it is still spoken for.

**Which pool the lock goes against** turns on one question: will what's already
committed last until the expected stock lands?

```
qualifying = shipments at that warehouse arriving within cover_days
if any qualifying:  lock expected first, then on-hand for the remainder
else:               lock on-hand
```

The point is to leave saleable stock with the wholesale team whenever an incoming
shipment can carry the lock instead. Same case rounding and same 10-case floor as
R1, judged on the whole regional need.

#### Where arrival dates come from

The restock report has no delivery dates, so the rule reads the detail behind its
"Wholesale Expected Qty" cell:

1. `GET /Orders/OnlineExpectedAvailableSubSelectView` — supplies the base filter.
2. `POST /Orders/OnlineExpectedAvailableSubPaged` — `pageInfo` + `filter`, the
   filter merged with `{warehouseId, retailProductId, retailProductNumber}`.

Two traps, both found against live data:

- **`expectedDays` is transit duration, not time until arrival.** On `24002-A` it
  departed 08-24 with `expectedDays` 53 and `deliveryDate` 10-16 — departure plus
  53 days. The rule computes days from today to `deliveryDate` instead; an
  overdue shipment reads as arriving now.
- **`totalQty` is 0 on every row** despite the portal's own grid template using
  it. The quantity is `quantityExpected`.

Only the products short of cover at a warehouse holding expected stock are looked
up — ~51 calls on a typical run, made on the same login as the main pull and saved
to `raw/arrivals.json` so `--replay` reproduces the run exactly.

A shipment with no usable delivery date is still recommended, but the row is
marked in the **Check** column and the reason says `ETA unknown — verify the
transport order`. Rare: on a recent pull, 0 of 91 shipments lacked a delivery
date.

## Tests

```bash
make test
```

They run off `tests/fixtures/rows.json` — real rows trimmed from a live pull —
so the suite needs no login and no network.

## Note on this machine's Python environment

`uv` writes its editable-install `.pth` files with the macOS `UF_HIDDEN` flag,
and CPython's `site` module silently skips hidden `.pth` files. So
`uv pip install -e .` reports success while `import restock_advisor` still
fails, and `chflags nohidden` doesn't stick — something re-applies it. The
`./restock` wrapper sets `PYTHONPATH` instead, which is unaffected. Use it
rather than the installed `restock` console script.
