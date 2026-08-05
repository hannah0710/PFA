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

### StockSnapshot (time-series, append-only)
- `id` (int, PK, auto)
- `product_id` (FK → Product)
- `snapshot_date` (date, indexed)
- `source` (string: "xlsx_import" | "warehouse_api")
- `us_stock` (int, nullable)
- `us_landing_cost` (float, nullable)
- `us_stock_value` (float, nullable)
- `china_stock` (int, nullable)
- `china_fob_cost` (float, nullable)
- `china_stock_value` (float, nullable)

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
POST /api/snapshots/import            # Trigger warehouse API import (future)
```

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
