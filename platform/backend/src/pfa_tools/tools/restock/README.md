# 补货建议 (Restock Advisor) — `tools/restock`

Pulls the sales/restock analysis report from biz.pfa.com, normalizes the
per-warehouse stock, ranks by last-7-day sales, and writes a review workbook and
HTML report for the top sellers.

Replaces the manual loop of exporting to Excel and reading stock levels out of
cells that pack several warehouses into one string (`"NJ(Heller): 340\nCA: 272"`).

Moved here from `PFA/restock-advisor` on 2026-10-08 without changing a rule:
replaying all 14 saved days (09-15 to 10-08) gives identical Actions /
Attention / Listing 调整 / 提示 sheets and an identical HTML report. Login is
the platform's shared one (one login serves every tool).

## Use

The pages: `./pfa web` → 补货建议 (http://127.0.0.1:8770/restock).

```bash
./pfa restock run                 # log in, pull, wash, write the run folder — every matching product
./pfa restock run --top 50        # cap the report to the top 50 sellers, for a shorter list
./pfa restock run --top 50 --all  # cap the report at 50, but still fetch everyone for an accurate total-available count
./pfa restock run --replay ~/.pfa-tools/restock/2026-09-13/raw   # re-wash a saved pull, no login
./pfa restock dump-schema         # one raw API row, for checking the field mapping
./pfa restock dump-products       # product master sample + how well origin joins onto the report
./pfa restock dump-orders         # unconfirmed orders behind release rule 2a
```

`--top` is the only cap in the pipeline — omit it and the run covers the whole
matching catalog, sorted best-seller-first (last-7-day qty). There used to be
a silent 200-product default; removed, because a plain run reading as
"everything" only some of the time was a trap. `--top N` is still there for
when a shorter list is genuinely what's wanted; `--all` only matters alongside
`--top`.

A Chrome window opens on the login page. Type your username, password, and
verification code; the tool takes the session from there and closes the window.
Nothing about the session is written to disk.

Each day lives in `~/.pfa-tools/restock/<date>/` (`PFA_DATA_DIR` moves it):

| File | What it is |
|---|---|
| `decisions.xlsx` | **Actions** (one row per recommended action), **Attention**, **Listing 调整** (locks on late shipments — adjust the live-stream listing), **提示** (add a production order / suspected delisted), **Top Sellers** (the washed data, one column per warehouse per metric), **Run Info** (the manifest) |
| `report.html` | Review page with thumbnails (CLI runs) |
| `raw/rows.json`, `raw/model.json`, `raw/arrivals.json`, `raw/products.json`, `raw/orders.json` | The untouched API responses — replayable, and an audit trail |
| `settings.json` | The settings this day was computed with |
| `boss.txt` | The external ad-hoc requests merged into this day |

**Every pull is kept** (`history.py`, from 2026-10-16). A day's folder only
holds its latest data, so before a second pull, a 「刷新待审核订单」, a
「查找释放订单」 or a changed external list overwrites anything, the copy about
to go is gzipped into `<date>/history/<HHMMSS>-<kind>/`, and each pull or
change is logged in `<date>/pulls.jsonl`. The 历史 page shows the log per day.

## Pages

| Page | What it's for |
|---|---|
| 概览 | Today's P0/P1, counts and pcs per operation, hints, data-freshness warning |
| 操作清单 | The decisions by operation (P0/P1 first, 「为什么」 shows the arithmetic), external ad-hoc requests merged in, warehouse / operation multi-select, Excel export |
| 需要关注 | Production orders, suspected delistings, listing changes, data anomalies, gaps no lever fixes |
| 参数设置 | Every threshold (defaults = the rules' original values); 「试算」 shows the change before 「保存并应用」 |
| 历史 | Every saved day, recomputable |

`api.py` serves them (`/api/restock/...`); the Svelte pages are in
`frontend/src/routes/restock/`.

**Settings** live in `~/.pfa-tools/restock/settings.json` (`settings.py`); the
CLI reads the same file. Each computed day snapshots the settings it used to
`<date>/settings.json`, so an old day reopens with its own parameters.

**Already ordered, waiting approval** (`pending.py`): Wait Auditing online
orders (biz.pfa.com/order/online-manage, MY TRADING and MY SALES) aren't in
the report's own wait-audit lock columns, so a suggestion acted on yesterday
came back the next morning. Each pull — and 「刷新待审核订单」 on 操作清单,
which also refreshes the product master — saves them to `raw/pending.json`.
Their lines come off both the system's suggestions and the external
requests, matched on wholesale product + warehouse + operation:

- an order with a destination warehouse (Booking into "… (E-commerce)",
  Transfer, External WH) counts as 锁定库存转电商仓;
- a LockStock order counts as 锁货 (the line's isExpectedLock decides
  whether expected or on-hand locks go first).

A suggestion with nothing left is dropped; what's left is rounded up to whole
cases, and the note says 「已扣除待审核订单 #单号 N 件」. On 10-09, the 3 pending
orders removed 16 rows and reduced 1.

External-request quantities are read by their unit: `PC` / `PCS` / `件` (or none)
are pieces, `CS` / `CASE(S)` / `箱` are cases (× case pack = pieces; with no
case pack the line is flagged and its pieces left blank). Quantities that aren't whole cases are rounded **down** to
whole cases; the note keeps the original. A code the report doesn't carry
takes its case pack from the product master (`saleCaseRate`).

**外部 adhoc 需求** (`boss.py`): paste a request as received (e.g. from the boss) (`Ethel仓释放` / `89156
2400PC` / `‼️` = urgent) into 操作清单. It's previewed line by line (unread
lines flagged), then saved to `<date>/boss.txt` and merged over the
system: same SKU + warehouse + operation → the request's quantity; opposite
direction (release vs lock/transfer) → the system's is dropped; extra lines added.
Every external line is **P0** (‼️ only marks the reason 紧急), and the reason
says so ("外部需求统一 P0（系统 P2）").
Codes match as people write them: the wholesale (ERP) number first, via the
product master (`24051-12` → retail `24051-B`; `88873` → the whole flavour
family), then the retail SKU as written, then retail SKUs starting with it
(`89156` → `89156-A`, `87643` → the bundle). A code matching several unrelated
products is flagged (请写全) instead of guessed. Headers accept the usual
wordings for 锁定库存转电商仓 (调拨电商仓 / 调电商仓 / 转电商 …).

`pipeline.py` holds the run itself (fetch / load / compute), shared by the CLI
and the web UI.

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

## Scope: jewelry is excluded

Products in the `Jewelry` category (饰品; SKUs all start `WA`) are dropped right
after washing — before ranking, velocity and every rule — so they never appear
in any sheet and don't count toward `--top N` (`fetch_top` keeps paging until it
has N non-jewelry products). Run Info records how many were dropped.

## 货号 instead of the retail SKU

Every sheet, the HTML report and the web pages show the 货号 — the wholesale
(ERP) number people work in — rather than the retail SKU: `24050-12-A` shows as
`24050-12`, `24051-B` as `24051-12`, `60393-4-COLOR_MIXING` as `60393`. The
number comes from the product master (`number`); for a SKU the master doesn't
know, `products.item_code` drops a trailing `-A`/`-B`, the bundle suffix and
any lettered parts. Actions and Top Sellers keep the retail SKU in an extra
「电商 SKU」 column. Rules still run on retail SKUs; only the display changes.

## Same product, two SKUs

`same_product.GROUPS` lists interchangeable SKUs — today only `RE89212-A` +
`89212-A` (an order for either ships from either's stock). Before velocity and
ranking, each group is merged into one row: sales and every warehouse's stock
summed, case packs required to match. The rules run on that row; afterwards
`split_decisions` hands each decision back to the member SKUs holding that
pool at that warehouse (largest first, whole cases), each keeping the merged
row's tier. Arrival lookups go out per member and are pooled under the merged
row. Add a tuple to `GROUPS` for a new pair.

## Bundles and flavour families (`units.py`)

Rules size stock in the units it physically moves in; reports keep the
report's own numbers.

- **Bundles** (`…-4-COLOR_MIXING`, `…-6COLOR_MIX`): one report piece is a bundle
  of N singles (N read from the SKU). All quantities are × N before the rules
  run, so transfers, locks and releases come out in singles.
- **Flavour families** (`60396-SWEET_GUAVA`, `60396-BLACK_PLUM`, …): SKUs sharing
  one wholesale product id (k of them = k flavours). E-commerce stock is per
  flavour; wholesale and lock pools are the base product's, a case holding
  every flavour equally. Each flavour is sized as "the family through this
  flavour" — its demand and e-commerce stock × k, shared pools once — so its
  gap is k × the flavour's own gap. Per region and action the family keeps
  the flavour needing most (releases: the least, and only if every flavour
  can spare it), labelled `60396（4 口味，按 VIOLET_ORCHID 计）`. Without this
  the shared pool was counted once per flavour.

## Negative expected stock

The API sometimes reports `quantityWholesaleExpected` below zero — more locked
against expected stock than is inbound (5 warehouse entries on 2026-10-07,
e.g. 60118-A at CA: -312 against 552 locked; likely a shipment that landed
without its locks moving to on-hand). It's washed to 0, so it can't drag
"wholesale saleable + expected" negative and fake a wholesale stock-out, and
each case lands on the 提示 sheet as 数据异常 for someone to check.

## Selling rate — `demand_daily`

Every rule sizes demand against `ProductRow.demand_daily`, set by
`velocity.apply()` once per run. The 7-day average lags a change — a product
pulled from the live-stream keeps a healthy average for a week while selling
nothing — so the report's last-1-day (`s1`) and last-2-days (`s2`, cumulative)
sales decide whether it still applies.

**Was the latest day recorded?** Judged once per pull: if every product has
`s1 == s2`, or every product has `s1 == 0`, it wasn't — `s2` is then read as the
latest day. Seen on 09-21, 09-28, 10-05 (Mondays; the weekend lands in one
figure) and 09-20 (every `s1` read 0).

**Store-wide rhythm.** Recent days run hotter than the 7-day average across the
whole store — ~1.7x on a normal weekday, ~2.5x on an unrecorded Monday — so a
product's recent rate is divided by the same ratio taken over every product
before it's compared to its own average. Without this, 55–139 products a day
read as surging.

| Status | Test (normalized rates) | `demand_daily` |
|---|---|---|
| 疑似下架 delisted | latest day ≤ 10% of avg7 — and the day before too, when the latest day was recorded | 0 — no R1/R2/R4; R3 hint only |
| 动销变慢 slowing | recent ≤ 50% of avg7 | recent rate |
| 新品/放量 surging | recent ≥ 2× avg7 | latest day, never below avg7 |
| 正常 normal | otherwise, or under five cases sold in 7 days | avg7 |

A product skipped on one day's stream isn't delisted — two quiet days are
needed. Products under five cases a week aren't classified at all: they sell
in lumps, and whether a single case lands in the last two days would flip them
between surging and delisted (50000-A did exactly that). On the saved pulls (jewelry excluded, five-case bar) this flags a
handful a day — roughly 1–5 delisted, 6–18 slowing, 3–8 surging.

**Unrefreshed sales.** A pull taken before the report refreshes carries the
previous day's sales (2026-10-07 at 08:46: 365 of 384 products identical to
10-06). Each run compares its 1/2/7/30-day sales with the latest earlier run
folder; when 90%+ match, the console and Run Info warn to re-run later. Status and basis show on Actions, Top Sellers
(销售状态 / 需求依据) and the console summary.

## Decision rules

**Too slow in a region → no new lock or transfer there.** Each region's share
of sales (美东 70% / 美西 30%, 设置 → 美东需求占比) over the last 7 days, per
day, must reach 1 piece (设置 → 地区日均不足多少不加锁货 / 调拨) for R1 to
transfer to that region's e-commerce warehouse, R2 to lock for it, or R4 to
move stock into it. Below that the region gets no suggestion and no
"缺口无法解决" row. A bundle counts in bundles sold, a flavour family on the
whole family's sales. Releases are unaffected. On 10-09 this took off 25
transfers and 29 locks (attention rows 253 → 140).

`rules/` holds the engine, the `Rule` protocol, and the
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

if total cases allocated == 0:  no action at all for this shortfall
else:                            one action row per source used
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
  what's locked there. There is no minimum-size floor below that — any amount
  that rounds up to at least one whole case is raised, down to a single case.
  (An earlier version dropped anything under 10 cases as "not worth the
  labor" — `MIN_TRANSFER_CASES`. Removed: a small movement can still be a
  meaningful dent in a small SKU's gap, and whether it's worth the labor is an
  operational call better made by whoever executes it than baked into the
  rule.)
- **Shortfalls that round down to zero cases are dropped** from the Actions
  sheet, which carries only movements that can actually be raised. The run
  reports how many were skipped — `blocked_summary()` in
  `rules/retail_cover.py`, on the CLI summary line and in the Run Info sheet.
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
lockable(shipment) = quantityExpected − quantityLock        (never below 0)
per warehouse, capped at the report's wholesale_expected, earliest shipment first

in time = lockable shipments arriving within cover_days (or with no usable ETA)
late    = lockable shipments arriving after cover_days

lock order:  expected (in time)  →  on-hand  →  expected (late, listing alert)
```

The point is to leave saleable stock with the wholesale team whenever an incoming
shipment can carry the lock instead. Same case rounding as R1, and same
no-minimum-floor rule: any amount that rounds up to at least one whole case is
raised.

**Expected locks don't fill the shelf (bridge).** Expected locks count toward the
60 days but can't be sold, or moved by R1, until they land. So where a region
holds expected locks, its usable stock (coverage without them) must also last the
R1 cover days (`heller_cover_days` 14 for NJ, `ca_cover_days` 10 for CA). The
shortfall is locked from wholesale saleable first and counts toward the 60-day
gap; anything left follows the order above. These rows say 「锁好后调到电商仓」 —
R1 raises the transfer once the lock shows up — and are tiered on the transfer
thresholds (PX when saleable stock alone is under a week). On 2026-12-22 60113-A at
CA had 0 retail, 0 locked on hand, 1,824 locked expected (91 days) and 888
saleable, and nothing was suggested; it now gets 9 cases at P0. Over 20 pulls this
adds 0–3 rows a day.

**Already-locked expected stock is never locked twice.** A shipment's
`quantityExpected` is its full size; whatever is already locked against it is in
`quantityLock`. On 2026-10-06, `24053-A` at Ethel had a 10-16 shipment of 3,360
fully locked, and the rule used to count it as lockable all over again. Only the
remainder counts now, and the warehouse total can't exceed the report's own
unlocked "Wholesale Expected Qty".

**Shipments that can't be locked are left out.** A shipment with status
Receiving (25, spelled "Receiveing" by the portal), or more than 15 days past
its delivery date (setting `expected_max_overdue_days`), isn't lockable:
`pipeline.compute` marks it (`lock_cover.mark_unreliable`), takes its unlocked
quantity out of `wholesale_expected` so every rule sees only lockable expected
stock, and lists it on the 提示 sheet as 期货异常 (2026-10-08: 39006-A was
locking a shipment due 02-19 — 231 days late — instead of its on-hand stock).

**One expected lock per SKU and warehouse.** On-time and late shipments are
separate pools inside R2, but the ERP allocates a lock across shipments
itself, so `pipeline.merge_expected_locks` sums them into one row; a late part
keeps the row's listing alert and is named in the reason.

**Late expected stock is a last resort, with a listing alert.** A shipment that
lands after current cover runs out is still worth locking once on-hand stock
is exhausted, but e-commerce will be out of stock in between. Those rows carry
`listing_risk`: the Actions sheet/panel's **直播提示** column gives the stockout
window (`期货 11-15 到货，预计 11-03 起断货约 12 天，请调整直播间 listing`), and
a separate **Listing 调整** sheet/panel rolls them up to one row per SKU ×
region for the live-stream team. That roll-up includes PX decisions held out
of Actions, since the stockout applies to them too. The ERP operation is
unchanged (`期货锁定`); only the hint column marks it as late.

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
- **`quantityExpected` includes what's already locked.** The locked part is
  `quantityLock`, and can exceed `quantityExpected` (seen on `87118-A` at
  Ethel). The lockable remainder is the difference, floored at 0.

Only the products short of cover at a warehouse holding expected stock are looked
up — ~51 calls on a typical run, made on the same login as the main pull and saved
to `raw/arrivals.json` so `--replay` reproduces the run exactly.

A shipment with no usable delivery date is still recommended, but the row is
marked in the **Check** column and the reason says `ETA unknown — verify the
transport order`. Rare: on a recent pull, 0 of 91 shipments lacked a delivery
date.

### Priority tiers — PX / P0 / P1 / P2

R1 and R2 answer "is there a gap, and can it be closed today" for every
product, every run — on a top-200 pull that's routinely a couple hundred
shortfalls a day, most of which can ride until tomorrow. `rules/priority.py`
layers an urgency tier on top of each side (transfer, lock) so a reader can
tell what needs a look *today*:

| Tier | Meaning |
|---|---|
| **P0** | cover is critically low right now |
| **P1** | worth doing today, not on fire |
| **P2** | a real gap, but there's runway |
| **PX** | a real gap, but the source side can't fix it — see below |
| *(blank)* | no gap, or no sales in the last 7 days to size one against |

```
transfer_days = { P0: < 3,  P1: < 7,           P2: ≥ 7  }   (against R1's cover_days)
lock_days     = { P0: < 14, P1: < 30,          P2: ≥ 30 }   (against R2's cover_days)
```

**PX — the lever doesn't fix it.** Before applying the day thresholds, each
side checks whether its own source pool could cover even a week of sales if
fully drained:

```
PX_SUPPLY_DAYS = 7

transfer source = locked-but-not-yet-moved stock at the destination's supply
                   chain (Heller then Ethel for NJ; CA for CA) — the same
                   pool R1 draws `From WH` from
lock source      = unlocked on-hand + unlocked incoming at the region's
                   warehouses — what R2 would lock *next*, not what's
                   already locked (that's coverage, not source)

if source < PX_SUPPLY_DAYS × daily_demand:  PX, regardless of cover_days
```

A SKU can look critical by cover_days (2 days of stock left) and still be
PX: if there's nothing left to transfer or lock, flagging it P0 just tells
someone to go execute a move that solves nothing — the actual problem is
upstream (nothing was bought, or nothing was locked yet). That's why PX
ranks *last*, not first: `P0 > P1 > P2 > PX`. It isn't "more urgent than
P0", it's "this lever doesn't fix it, look elsewhere (procurement, buying)."

**PX is independent of `blocked_reason`.** R1/R2 no longer have a minimum-size
floor (an earlier version dropped anything under 10 cases as "not worth the
labor" — `MIN_TRANSFER_CASES`/`MIN_LOCK_CASES`, removed — see the R1/R2
sections above), so `blocked_reason` now fires only when literally nothing
rounds up to even one whole case (`BLOCKED_NO_LOCK`/`BLOCKED_NOTHING_LOCKABLE`).
That's a different test from PX: PX asks whether fully draining the source
would matter, using raw pieces against 7 days of demand; `blocked_reason`
asks whether anything at the source rounds up to a whole case. In practice
the two now coincide almost every time — if nothing rounds up to a case, the
source is certainly short of a week's demand too — but a large case pack can
still separate them: a source with plenty of pieces relative to demand (not
PX) can round *down* to zero whole cases at a big enough pack, and still be
blocked. `RegionPriority.needs_attention` (the blocked question) and
`.transfer_priority`/`.lock_priority` (the PX question) are deliberately two
different properties — an earlier draft used a flat "50 pieces" and then a
flat "10 cases" as the PX line before landing on the relative,
velocity-scaled version above (moving the line to "however many pieces 7
days of sales is" rather than a number that means something different for a
fast SKU than a slow one).

**Where it surfaces:**

- **Actions sheet / HTML "Recommended actions"** — a `Priority` column, one
  tier per decision row. Always P0/P1/P2: a decision only exists when R1/R2
  found something viable to draw on, and `cli.py` holds PX ones out even when
  they are viable (see below) — so this column never reads PX in the real
  report. Sorted most-urgent-first.
- **Attention sheet / HTML "Attention" panel** — gaps Actions can't show
  cleanly, one row per flagged side (transfer, lock), for either of two
  reasons the Reason column names: *blocked* (nothing viable — the Chinese
  blocked-reason text from `report/labels.py`), or *viable but PX* (a real
  decision existed — the Reason column says how many cases — but the
  region's raw source is too thin to matter even fully drained; see below).
  This can be P0/P1/P2 *or* PX independently of which of the two applies — a
  gap blocked because nothing rounds up to a case can still show a real
  day-count tier here even when it isn't PX.
- **Run Info sheet / console summary** — tier counts for both Actions and
  Attention (`Priority — Actions P0`, `Priority — Attention PX`, …), built by
  `decision_tier_counts()` / `attention_tier_counts()` so the summary number
  and the sheet it summarizes can't drift apart. The console also prints a
  one-line count of how many decisions got redirected for being PX (`N
  action(s) drew on at least 1 case but the source is PX-thin … moved to
  Attention instead of Actions`) when any did.

**PX decisions are redirected to Attention, not just flagged.** A decision
can be real (something rounded up to at least a case) and still be PX — the
region's *raw* source is too thin to matter even fully drained (see
`_classify_transfer`/`_classify_lock`). Raising that as an Actions row reads
as "go do this and the problem's solved", which isn't true — the actual
problem is upstream (nothing was bought or locked in time). So `cli.py`
computes `priority_for_decision()` for every decision `engine.run()`
produces and holds the PX ones out of what goes to `decisions.xlsx` /
`report.html`; `RegionPriority.needs_attention` (and the new
`transfer_needs_attention` / `lock_needs_attention`) is what makes the
matching row land on Attention instead, with a reason that names the case
count that was actually moved/locked (`labels.px_reason_zh`) so the reader
can see it wasn't nothing, just not enough. This filtering lives in `cli.py`,
not in `write_workbook`/`write_html` themselves — a caller that passes
`engine.run()`'s raw output straight to either of those (a few tests do, on
purpose, to exercise the unfiltered rendering path) will still see PX rows
in Actions.

**HTML "Recommended actions" defaults to P0/P1.** With a couple hundred
decisions a day, most of them P2, the ones someone should act on today get
buried. The panel opens showing only P0/P1 rows, with a "Show all (N)" button
that reveals the rest (P2, plus PX in the rare case a caller skipped the
`cli.py` filtering above) in place — nothing is dropped or re-fetched, the
other rows are already in the page, just marked `is-extra` and hidden by CSS
until the button is clicked. The xlsx Actions sheet is unaffected — it
already has its own auto-filter on the `Priority` column for the same job in
Excel.

**Sales Rank.** Both the Actions and Attention sheets (and their HTML
equivalents) also carry a `Sales Rank` column: the product's 1-based rank by
last-7-day sales among everything this run covered (best seller = 1), same
numbering as the `Rank` column on the Top Sellers sheet. `Priority` says how
urgent the gap is; `Sales Rank` says how much volume is behind it — a P1 on
your #3 seller and a P1 on your #180th are the same urgency tier but not the
same stakes, and only one of those columns tells you which is which. It's
set once, in `rules/engine.run()` (for decisions) and
`rules/priority.assess_priorities()` (for `RegionPriority`), from the same
ranking `top_n`/`rank_by_sales` produced — no rule computes it itself, and it
relies on the caller having already sorted `products` by sales before either
function runs (true of every CLI path).

A product with no gap on either side, or no sales in the last 7 days,
contributes no `RegionPriority` row at all — not even a blank-priority one.

### R3 — release locked stock (锁定库存释放)

Per region, against `demand_daily` × the region's share. SKUs starting `OL`
are e-commerce-only and never released.

```
locked      = approved locks: local + transfer + expected
e-com stock = retail saleable + locked
releasable  = locked − what R1 moves into retail − what R4 ships out
```

- **2a — wholesale out, customers waiting:** region's wholesale saleable +
  expected is under one case, e-com stock covers > 45 days, *and* the SKU has
  unconfirmed wholesale orders (DC Temu, customer code 026691, excluded) whose
  fulfilment warehouse is in that region → release min(everything above 45
  days, those orders rounded up to whole cases) (P1), plus a 增加生产单 hint.
  The orders come from the sale-stock page's order list
  (`/Orders/OrderLockPaged`, status 10 "Wait Auditing", queried per company +
  warehouse: Ethel/Heller → NJ, Vernon 2640 → CA; Onderdonk ignored), only for
  SKUs where 2a could fire, saved to `raw/orders.json`. DC Temu's customer id
  is looked up by code (`/Customers/CustomerSelectorPaged`). An order also
  has to be live and priced like wholesale: expected ship date no more than
  14 days past (60 of 83 unconfirmed orders on 10-07 were 60+ days late), and
  this SKU's line — after line and percentage order discounts, from
  `/Orders/OrderDetails` — at least 90% of the product's unit price
  (product master `price`). The console prints how many orders each check
  dropped. A run without
  that file (older replays, a failed lookup) skips 2a and says so.
  `./pfa restock dump-orders` checks the order sums against the page's
  uncommitted numbers.
- **2b — overhang:** locks cover > 180 days at the region's share of
  max(30-day average, 7-day average, last-2-days average) → release
  everything above 120 days (P2). The fastest of the three sizes it, so a
  product picking up again isn't released on a slow month and a quiet
  weekend never triggers it. Not gated on the velocity status. Released expected locks first, then transfer,
  then on-hand, so the stock e-commerce sells from stays put.
- **Delisted:** no release — a 提示 row, "疑似下架，已锁定 N 件，建议释放 N 件",
  for a person to confirm.

Both firing → the larger release wins. NJ releases Ethel before Heller; 2a
releases on-hand first (customers are waiting), 2b expected first. Whole
cases, rounded down. R2 and R3
rarely both act on one region in a run (2a needs wholesale empty; 2b needs
> 180 days of locks at the 30-day rate, where R2 targets 60).

### R4 — cross-region transfer (美东调美西 / 美西调美东)

Top 200 sellers only. Which way a product may move is decided by its origin,
from the product master (`/Products/ProductPaged` → `originName`, joined on the
report's `wholesaleProductId`; `products.py`):

| Lane | Origin | Dest short of | Source keeps | Fill dest to |
|---|---|---|---|---|
| 美东调美西 | India, Turkey | 30 days | 120 days | 90 days |
| 美西调美东 | China | 30 days | 60 days | 60 days |

```
dest e-com    = R2 coverage at the destination
dest lockable = wholesale saleable + unlocked expected landing within 30 days
source stock  = R2 coverage at the source + wholesale saleable
move          = min(fill × dest demand − dest e-com, source stock − keep × source demand)
```

Fires only when dest e-com < 30 days and dest lockable < one case. Ships the
source's approved local locks first, then wholesale saleable (Ethel before
Heller), net of what R1 moves and R2 locks there. P0 under 14 days at the
destination, else P1. The destination's Attention row notes
"已建议美东调美西 N 箱".

**R4 before R3.** A region running out comes before handing surplus back to
wholesale, so R3 nets R4's outflow rather than the reverse.

## Tests

```bash
make test        # from platform/
```

`backend/tests/restock/` runs off `fixtures/rows.json` — real rows trimmed from
a live pull — so the suite needs no login and no network.
