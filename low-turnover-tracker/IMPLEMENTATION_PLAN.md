# Low-Turnover Stock Tracking Dashboard — Implementation Plan

## Status: Implemented

## Data Analysis Results

**Data source:** `/Users/hyang/documents/pfa/low_turnover/Brooklyn+Office+Low-moving+Stock+0729_updated.xlsx`

### Sheet Names (exact)
- Sheet 1: `"Brooklyn Office Low Turnover "` (note trailing space)
- Sheet 2: `"United Scents(includ Brooklyn)"` (note: "includ" not "including")

### Row Ranges
- Sheet 1: Data rows 2–51 (50 SKUs), Row 52 is totals → skip
- Sheet 2: Data rows 2–116 (115 SKUs), Row 117 has totals formulas (values not computed) → skip

### SKU Counts (verified)
- Brooklyn SKUs: 50
- United Scents SKUs: 115
- Overlap: 50 (all Brooklyn SKUs now appear in US sheet)
- Brooklyn-only: 0
- US-only: 65
- **Total unique: 115**

### Brooklyn-Only SKUs
None — all 29 former Brooklyn-only SKUs were merged into the United Scents sheet (rows 88–116) by `merge_brooklyn_to_us.py`.

### Column Layout (both sheets, 0-indexed)
| Index | Column |
|-------|--------|
| 0 | Row number (sequential) |
| 1 | SKU |
| 2 | PIC (images embedded as drawings, not cell values) |
| 3 | US STOCK |
| 4 | US Landing Cost |
| 5 | US Stock Value (formula: col3 * col4) |
| 6 | CHINA STOCK |
| 7 | China FOB Cost |
| 8 | China Stock Value (formula: col6 * col7) |

### Data Quirks
- Cost/value fields use literal string `"/"` for not-applicable → map to `None`
- Value columns contain formulas — use `data_only=True` to get computed values
- Some rows have `CN_COST` with a value but `CN_STOCK=0`, resulting in `CN_VAL=0`
- For overlapping SKUs, Sheet 2 data may differ (e.g., SKU 88291 has US_COST=2.84 in Sheet 1 but 3.84 in Sheet 2; 89555 has different US_STOCK values) → **use Sheet 2 as canonical** for overlapping SKUs
- SKU 89705 has CN_STOCK=48 in Sheet 2 but 0 in Sheet 1 (another reason to prefer Sheet 2)
- **Merged rows (88–116):** The 29 merged SKUs contain formulas for value columns (F, I) but `data_only=True` returns `None` because the file was never opened in Excel after merging. The parser must compute values manually: `US Stock Value = US Stock × US Landing Cost` and `CN Stock Value = CN Stock × CN FOB Cost` when cell values are `None` but stock and cost are available.
- **Totals row 117:** Also contains formulas that return `None` with `data_only=True` — skip this row (already excluded by row range)

### Images
- `openpyxl` `ws._images` returns 0 for both sheets (images are embedded via drawing XML, not cell images)
- Images exist in the xlsx zip under `xl/media/` — need to extract via zipfile and map to SKUs using drawing XML
- Drawing XML files map images to rows via `twoCellAnchor` elements

---

## Tech Stack

| Layer | Choice |
|-------|--------|
| Backend | FastAPI (Python) |
| Database | SQLite (via SQLModel + aiosqlite) |
| XLSX parsing | openpyxl |
| Frontend | SvelteKit |
| Charts | Chart.js via svelte-chartjs |
| CSS | Tailwind CSS |

---

## Project Structure

```
low-turnover-tracker/
├── backend/
│   ├── pyproject.toml
│   └── app/
│       ├── main.py                  # FastAPI app, CORS, lifespan
│       ├── config.py                # Settings (DB path, CORS)
│       ├── database.py              # SQLite engine + session
│       ├── models.py                # Product, StockSnapshot, ImportLog
│       ├── schemas.py               # Pydantic response models
│       ├── seed.py                  # Parse xlsx → seed DB + extract images
│       ├── routers/
│       │   ├── products.py          # /api/products endpoints
│       │   ├── snapshots.py         # /api/snapshots endpoints
│       │   └── metrics.py           # /api/metrics (KPIs, trends)
│       └── services/
│           ├── xlsx_parser.py       # Parse xlsx, handle "/", extract images
│           ├── snapshot_service.py   # Snapshot CRUD + diff calculations
│           └── warehouse_api.py     # Stub for future API integration
├── frontend/
│   └── src/
│       ├── lib/
│       │   ├── api.ts               # Typed fetch wrapper
│       │   ├── types.ts             # TS interfaces matching API
│       │   └── utils.ts             # Currency/number formatters
│       ├── components/
│       │   ├── SummaryCards.svelte   # 4 KPI cards
│       │   ├── ProgressGauge.svelte  # Burn-down toward zero goal
│       │   ├── StockTrendChart.svelte # Line chart: stock over time
│       │   ├── ValueBreakdown.svelte  # Bar chart: US vs China value
│       │   ├── ProductTable.svelte   # Searchable/sortable table
│       │   └── StockHistory.svelte   # Per-SKU timeline chart
│       └── routes/
│           ├── +layout.svelte       # Header + segment filter
│           ├── +page.svelte         # Dashboard home
│           └── products/
│               ├── +page.svelte     # Full product table
│               └── [sku]/+page.svelte # Product detail
└── Makefile                         # dev, seed, build commands
```

---

## Data Model

### Product (master table, 115 rows)
- `id` (int, PK, auto)
- `sku` (string, unique, indexed)
- `is_brooklyn` (boolean) — true if SKU appears in Brooklyn sheet
- `image_filename` (string, nullable)

### StockSnapshot (time-series, one row per product per snapshot_date)
- `id` (int, PK, auto)
- `product_id` (FK → Product)
- `snapshot_date` (date, indexed) — one row per product per date; a same-day re-import updates the row in place rather than duplicating it
- `source` (string: "xlsx_import" | "warehouse_api")
- `us_stock` (int, nullable) — aggregate current US stock (Ethel + Heller + Vernon current)
- `us_landing_cost` (float, nullable)
- `us_stock_value` (float, nullable)
- `china_stock` (int, nullable) — aggregate origin-side stock (pending transfer + in production)
- `china_fob_cost` (float, nullable)
- `china_stock_value` (float, nullable)
- `ethel_current_stock`, `heller_current_stock`, `vernon_current_stock` (int, nullable) — per-warehouse physical stock
- `ethel_expected_stock`, `heller_expected_stock`, `vernon_expected_stock` (int, nullable) — per-warehouse incoming/expected stock
- `pending_transfer_stock`, `in_production_stock` (int, nullable) — origin-side (China) stock breakdown
- `api_last_updated` (datetime, nullable) — `lastUpdated` from the warehouse API response

Added by the warehouse API integration (backend/app/models.py). Because the SQLite DB already had 115 seeded rows, these columns are added to an existing DB via a lightweight `ALTER TABLE` migration in `backend/app/database.py:init_db()` (SQLModel's `create_all()` only creates missing tables, not missing columns).

### ImportLog (audit trail)
- `id` (int, PK, auto)
- `import_date` (datetime)
- `source` (string)
- `snapshot_date` (date)
- `products_imported` (int)
- `status` (string)

---

## API Endpoints

```
GET  /api/products                    # ?brooklyn_only=true&search=&sort_by=
GET  /api/products/{sku}              # Single product + latest snapshot
GET  /api/products/{sku}/history      # All snapshots for one SKU
GET  /api/products/{sku}/image        # Product image PNG

GET  /api/snapshots                   # List available snapshot dates

GET  /api/metrics/summary             # KPIs
GET  /api/metrics/trends              # Time-series aggregates
GET  /api/metrics/goal-progress       # Projected vs actual

POST /api/upload/xlsx                 # Upload new xlsx
POST /api/snapshots/import            # Trigger warehouse API import — implemented, see below
```

---

## Warehouse API Integration

**Status: Implemented** (backend/app/services/warehouse_api.py, snapshot_service.py, routers/snapshots.py)

The original requirements doc (`仓库库存查询 API 需求文档.docx`) specified `GET /api/warehouse/inventory`. The API actually shipped as:

```
POST https://bizserv.pfa.com/api/warehouse/inventory
Header: Authorization: yunshu-api <token>
Body:   { "skuList": ["10810", "09121"] }   # empty/omitted list is documented to return all SKUs,
                                              # but this project always sends the full list of
                                              # currently-tracked SKUs explicitly
```

Response (confirmed against the live endpoint):
```json
{
  "success": true,
  "errorCode": "",
  "message": "",
  "data": [
    {
      "sku": "88291",
      "usStock": {
        "ethelCurrentStock": 120, "hellerCurrentStock": 35, "vernonCurrentStock": 18,
        "ethelExpectedStock": 15, "hellerExpectedStock": 10, "vernonExpectedStock": 5
      },
      "originStock": { "pendingTransferStock": 280, "inProductionStock": 500 },
      "skuNotExist": false,
      "lastUpdated": "2026-08-01T08:30:15+08:00"
    }
  ]
}
```

**Credentials**: `WAREHOUSE_API_URL` / `WAREHOUSE_API_AUTH` live in `backend/.env` (gitignored — see `backend/.env.example` for the template). Never hardcoded in source. `config.py` loads them via `python-dotenv`.

**SKU roster — the source xlsx is canonical, not the DB**: every refresh queries exactly the SKUs listed in the original `Brooklyn+Office+Low-moving+Stock+0729_updated.xlsx` (`xlsx_parser.get_tracked_skus()`, reading the SKU column of both tabs), never whatever happens to already be in the `product` table. **To track a new SKU in the future, add a row to that xlsx** — the next refresh (manual or scheduled) picks it up automatically, no re-seed or code change needed. (An explicit `sku_list` can still be passed to the endpoint/service for ad-hoc/testing queries, bypassing the xlsx.)

**Only `source="warehouse_api"` snapshots represent real stock levels.** `import_from_warehouse_api` only ever inserts or updates rows with `source="warehouse_api"`, matched on `(product_id, today's date)` — calling it twice in one day updates that day's row in place instead of duplicating it.

**Import logic** (`snapshot_service.import_from_warehouse_api`):
- SKUs the API doesn't recognize (`skuNotExist: true`) are skipped and reported back in `skus_not_found`, not treated as a hard failure.
- SKUs the API recognizes but we don't have as a `Product` yet (i.e. newly added to the xlsx since the last seed) are auto-created, with `is_brooklyn` set from whichever xlsx tab the SKU came from.
- The API deliberately excludes cost. Every snapshot copies `us_landing_cost` / `china_fob_cost` straight from `Product` (see "Baseline correction" below for why cost lives there now) and recomputes `*_stock_value` from the new stock numbers; if a product has no cost on file (e.g. a SKU that's brand new to the xlsx), value fields stay `null` until cost is entered some other way.
- `us_stock` = ethel + heller + vernon *current* stock. `china_stock` = pending transfer + in production (closest analog to the old spreadsheet's "China Stock" column). The full per-warehouse/expected/origin breakdown is stored on the snapshot too, for future UI use.
- Every run writes an `ImportLog` row (`source="warehouse_api"`).

**Known limitation**: dashboard aggregates (`/api/metrics/summary`, `/trends`) sum whichever products have a snapshot on the latest `snapshot_date` across the whole table. A *partial* refresh (explicit `sku_list` covering only some SKUs) will temporarily skew totals until the next full refresh. The recommended usage — refresh with no `sku_list`, which covers all tracked SKUs at once — doesn't hit this.

**Triggering a refresh**:
- Manually: the "刷新库存数据" button on the dashboard (`frontend/src/routes/+page.svelte`) calls `POST /api/snapshots/import`.
- Recommended cadence per the requirements doc: once daily; hourly is supported if needed. No scheduler is wired up yet — running it on a cron (e.g. a daily hit to the endpoint from the deployment host) is a natural next step once this is deployed.

---

## Baseline correction: manual-count xlsx stock numbers dropped

**Status: Implemented**

The xlsx's stock *quantities* came from a manual warehouse count and turned out to be unreliable — the Value Reduction Goal gauge was pinned at 0% because the "initial" baseline (the manually-counted 2026-07-29 numbers) was inflated relative to the real, API-sourced stock levels, so the gauge's `achieved` was always negative and got floor-clamped to zero client-side.

Fix: the xlsx is now used **only** to determine which SKUs to track, `is_brooklyn`, product images, and cost (see below) — never stock quantities.

- **`seed.py`** parses the xlsx and creates `Product` rows only (sku, is_brooklyn, image, cost). It no longer creates a `StockSnapshot`. There is no "xlsx baseline" snapshot anymore.
- **Cost moved from `StockSnapshot` to `Product`** (`Product.us_landing_cost` / `Product.china_fob_cost`). Cost is reference/master data, not a time series — it doesn't come from the warehouse API and doesn't need a snapshot-per-day history. `import_from_warehouse_api` now reads cost directly off `Product` for every snapshot, instead of the old "carry forward from the previous snapshot" logic.
- **All metrics/product queries now filter to `StockSnapshot.source == "warehouse_api"`** (`_REAL_STOCK_SOURCE` in `routers/metrics.py` and `routers/products.py`) — `/api/metrics/summary`, `/trends`, `/goal-progress`, and every per-product snapshot list (`baseline_snapshot`, `latest_snapshot`, `previous_snapshot`, `/api/products/{sku}/history`) now only ever see real, API-sourced stock levels. The **first warehouse API refresh (2026-08-07) is the effective baseline** for goal-progress and for the Movers section's "change since baseline."
- **Migration on an existing DB** (`database.py:init_db()`): adds the two new `Product` columns, then backfills them once from whatever cost values happen to be sitting on that product's old `xlsx_import` snapshot row (the cost numbers, not the stock numbers, were trustworthy). The old `xlsx_import` `StockSnapshot` rows are **left in the DB untouched** but are now invisible to every query — kept for audit/history rather than deleted. Delete them manually if you want a fully clean slate.

---

## Build Sequence

1. Backend data layer: models.py, database.py, config.py
2. XLSX parser + seed: xlsx_parser.py, seed.py
3. API endpoints: routers + schemas
4. Frontend scaffold: SvelteKit init, Tailwind, api.ts, layout
5. Product table page
6. Dashboard page with KPI cards, charts
7. Product detail page
8. Polish: loading states, error handling

---

## Verification Checklist

- [ ] `SELECT count(*) FROM product` = 115
- [ ] `SELECT count(*) FROM stocksnapshot` = 115
- [ ] API docs at http://localhost:8000/docs
- [ ] Dashboard KPIs match xlsx totals
- [ ] Product table shows 115 SKUs (50 Brooklyn, all also in US sheet, 0 Brooklyn-only)
- [ ] Brooklyn filter works (50 SKUs marked as Brooklyn)
- [ ] Product detail shows stock data and image
- [ ] Product images render correctly

---

## Claude Code Session Reference

Full conversation transcript for resuming implementation:
`/Users/hyang/.claude/projects/-Users-hyang/00923913-bbd4-403c-8a52-8713cf8b1290.jsonl`
