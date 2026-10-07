# price-watch

Archives every enabled product's tier prices (零售 / 批发 / 进口) from
biz.pfa.com on each run, and lists the SKUs whose **wholesale case price**
changed since the previous run.

The portal keeps no price history, so the archive in `data/prices.db` *is* the
history — commit it after each run.

## Usage

```bash
make install        # once
./pricewatch run    # log in → pull → archive → diff vs last run → Excel
```

`run` opens a Chrome window; log in there (the verification code means this
can't be unattended). The report lands in `out/<date>/price-changes-*.xlsx`.

| Command | What it does |
|---|---|
| `./pricewatch run` | Pull, archive, and report changes since the previous run |
| `./pricewatch diff --from 2026-10-07 [--to 2026-10-21]` | Compare two archived runs (id or date), no login |
| `./pricewatch history 61320` | One SKU's archived prices, all three tiers |
| `./pricewatch runs` | List archived snapshots |

The first run has nothing to compare against: it sets the baseline and lists
the SKUs whose wholesale price was edited in the last 30 days (by the portal's
own `updateTime`, so without an old price).

## What is reported

| Sheet | Meaning |
|---|---|
| 批发价变动 | Priced in both runs, value differs — old, new, delta, %, edit time, editor |
| 新设或清空 | Went from no price to a price, or the reverse (0 and missing both mean "no price") |
| 新增或下架SKU | SKU present in only one of the two runs |
| 说明 | Which two runs were compared, and the counts |

Only the wholesale tier's `casePrice` triggers a report, but all three tiers
and all four price fields are archived. To watch something else, change
`WATCH_TIER` / `WATCH_FIELD` in `src/price_watch/config.py` — past runs can
then be re-compared with `diff`.

## How this talks to biz.pfa.com

Read-only, as the logged-in user (token from the page's localStorage `ide`,
held in memory only). Host `https://bizserv.pfa.com`:

| Purpose | Endpoint |
|---|---|
| Default filter | `GET /Products/ProductManage` |
| Products + prices | `POST /Products/ProductPaged` (form fields `pageInfo`, `filter`, both JSON) |
| Editor's name for changed SKUs | `GET /Products/ProductSalePriceSave?productId=` |

Each row's `prices` array has one entry per `customerCategoryType`
(1 retail, 2 wholesale, 3 import), in no fixed order.

## Going unattended

See `docs/price-api-request.md` — a request for an open-API price endpoint
with the static key, like `/api/warehouse/cost`. Once it exists, add an
`OpenApiSource` in `sources.py` returning the same `Snapshot` and schedule it.
