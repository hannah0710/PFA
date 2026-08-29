# Low-Turnover Product Tracker (PFA consumer goods) — Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

> **STATUS — executed 2026-08-28 on branch `feat/low-turnover-tracker-pfa`.** All 14 tasks complete, spec + code-quality reviewed, verified end-to-end against the live PFA APIs and in the browser.
> **Correction:** the source xlsx has **542 data rows but only 540 UNIQUE SKUs** — two rows are exact duplicates (SKU `50540`, SKU `36336`). `parse_xlsx` dedupes them and `Product.sku` is `unique=True`, so every "542" below should read **540**. Real refresh imported 540 SKUs, total stock value ≈ $4,048,846. Toolchain is Python 3.14 / pytest 9 (plan text names older versions; no behavior impact).
> **Minor deviations, all reviewed & accepted:** `pyproject.toml` needed `[tool.hatch.build.targets.wheel] packages = ["app"]`; `database.py` imports the models module so `create_all` sees the tables; a `frontend/vitest.config.ts` was added (SvelteKit's vite plugin breaks a bare `vitest run`); `origin_country` turned out to hold ~17 countries plus a `"0"` sentinel for "missing" — the UI renders `"0"`/null as `—`.
> **Follow-ups (not blocking, noted during review):** account for SKUs the inventory API omits entirely; write a `status="failed"` ImportLog when an API call raises; pin the snapshot-date timezone; consider `Numeric` columns for money.

**Goal:** Build a stock-tracking dashboard for the 542 low-turnover consumer-goods SKUs in `产品库存信息.xlsx`, mirroring the existing United Scents tracker at `../low-turnover-tracker`, with stock pulled from the warehouse inventory API and cost pulled from the new warehouse cost API.

**Architecture:** A FastAPI + SQLite backend seeds a product roster (SKU, origin country, image) from the xlsx, then a daily job calls two PFA APIs — inventory (`/api/warehouse/inventory`) for per-warehouse stock and cost (`/api/warehouse/cost`) for landing/FOB cost — writing one `StockSnapshot` per SKU per day and keeping cost as master data on `Product`. A SvelteKit static SPA (Svelte 5 runes, Chart.js, en/zh i18n) renders KPI cards, a burn-down gauge, a stock-trend chart, movers, a sortable product table, and per-SKU detail pages. All monetary/stock aggregates come only from `warehouse_api`-sourced snapshots; the xlsx's stock numbers are never trusted (same rule as the reference).

**Tech Stack:** Python 3.11+, FastAPI, SQLModel + aiosqlite, openpyxl, httpx, APScheduler, pytest + pytest-asyncio + respx. SvelteKit 2 + Svelte 5, `@sveltejs/adapter-static`, Tailwind v4 (via `@tailwindcss/vite`), Chart.js 4, Vitest.

---

## Context & Key Facts (verified against live systems on 2026-08-28)

### Source file: `产品库存信息.xlsx` (copied to `backend/data/source.xlsx`)

- **One sheet only, named `Sheet2`.** Data rows **2–543** (542 SKUs). `max_col = 10`.
- Column layout (1-based, openpyxl):

  | Col | Header | Meaning | Notes |
  |-----|--------|---------|-------|
  | 1 | *(none)* | sequential row number | ignore |
  | 2 | `SKU` | SKU string | mix of numeric (`48261`) and alphanumeric (`ZY-NEON-REG`) — always `str(...).strip()` |
  | 3 | `PIC` | product image | embedded drawing, not a cell value |
  | 4 | `US STOCK` | manual-count US stock | **ignored** (unreliable, see reference) |
  | 5 | `US Landing Cost` | empty in file | filled from cost API |
  | 6 | `US Stock Value` | empty | computed from API |
  | 7 | `CHINA STOCK` | manual-count origin stock | **ignored** |
  | 8 | `China FoB Cost` | empty | filled from cost API |
  | 9 | `China Stock Value` | empty | computed from API |
  | 10 | `原产地` | origin country: `越南` / `中国` / `美国` (Vietnam / China / USA) | stored on `Product.origin_country`, displayed only — **no segmentation/filtering** |

- **Images:** 540 JPEGs in `xl/media/`, one drawing part `xl/drawings/drawing1.xml`, 547 `xdr:twoCellAnchor` elements, each with an `xdr:from/xdr:row` (0-based) and an `a:blip r:embed` rId that resolves via `xl/drawings/_rels/drawing1.xml.rels` to `xl/media/imageN.jpeg`. Row→SKU via column 2. Extraction is simpler than the reference (single sheet, single drawing) — do **not** copy the reference's two-sheet drawing-discovery logic.

### Inventory API — **identical shape to the reference**

```
POST https://bizserv.pfa.com/api/warehouse/inventory
Header: Authorization: yunshu-api <TOKEN>
Body:   {"skuList": ["48261", "ZY-NEON-REG", ...]}
```
```json
{ "success": true, "errorCode": "", "message": "", "data": [
  { "sku": "48261",
    "usStock": { "ethelCurrentStock": 1880, "hellerCurrentStock": 0, "vernonCurrentStock": 94,
                 "ethelExpectedStock": 0, "hellerExpectedStock": 0, "vernonExpectedStock": 96 },
    "originStock": { "pendingTransferStock": 0, "inProductionStock": 0 },
    "skuNotExist": false, "lastUpdated": "2026-08-29T07:45:55.048+08:00" } ] }
```
`us_stock` = ethel+heller+vernon **current**. `china_stock` = pendingTransfer + inProduction.

### Cost API — **new**

```
POST https://bizserv.pfa.com/api/warehouse/cost
Header: Authorization: yunshu-api <TOKEN>   (same token as inventory)
Body:   {"skuList": ["10810", "09121", ...]}
```
```json
{ "success": true, "errorCode": "", "message": "", "data": [
  { "sku": "10810",
    "cost": { "msLandingCost": 0.5538, "mtLandingCost": 0.5825, "originFobCost": 0.448 },
    "currency": "USD", "lastUpdated": "2026-08-29T07:45:47.182+08:00", "skuNotExist": false } ] }
```

**Decisions locked in (from the requester):**
1. **Cost mapping:** `Product.us_landing_cost = cost.msLandingCost`; `Product.china_fob_cost = cost.originFobCost`. `mtLandingCost` is **not** stored (YAGNI — revisit only if asked).
2. **No segmentation.** Remove the Brooklyn/United-Scents `segment` concept entirely (query param, `SEGMENT_TARGETS`, `_apply_segment_filter`, `is_brooklyn`, the dashboard toggle, the products-page "Brooklyn only" filter). All metrics are global over all 542 SKUs.
3. **Goal gauge:** keep it, but drive `target_value` / `deadline` from config (`GOAL_TARGET_VALUE`, `GOAL_DEADLINE`) with a placeholder `GOAL_TARGET_VALUE = 0` until a real number is supplied. When target is `0`/unset, the gauge shows `0.0%` (acceptable placeholder behavior).
4. **Stock source:** API only. The xlsx seeds roster + `origin_country` + images. No baseline snapshot from xlsx. First `warehouse_api` refresh is the effective baseline.

### Auth token

Lives only in `backend/.env` as `WAREHOUSE_API_AUTH=yunshu-api <TOKEN>` (gitignored). `.env.example` ships the placeholder. Never hardcode. The reference's existing token works for both endpoints.

### What is NOT in scope for v1

- Origin-country filtering UI (explicitly declined).
- `mtLandingCost` storage.
- Editing cost by hand in the UI.
- Auth on the tracker's own API.
- Chunking the API calls (542 SKUs in one POST is fine — the reference sends its full list in one call; add chunking only if a real 4xx/timeout appears).

---

## File Structure

```
low-turnover-tracker-pfa/
├── Makefile                              # dev / seed / reseed / build / install / clean  (copy from reference, paths unchanged)
├── docs/superpowers/plans/2026-08-28-low-turnover-tracker-pfa.md   # this file
├── backend/
│   ├── pyproject.toml                    # reference deps + pytest-asyncio, respx
│   ├── .gitignore                        # .venv, .env, data/*.db, static/images/*
│   ├── .env.example                      # WAREHOUSE_INVENTORY_URL, WAREHOUSE_COST_URL, WAREHOUSE_API_AUTH, GOAL_TARGET_VALUE, GOAL_DEADLINE
│   ├── .env                              # real token (created by hand, gitignored)
│   ├── data/
│   │   └── source.xlsx                   # byte copy of 产品库存信息.xlsx
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                       # FastAPI app, CORS, static mount, APScheduler daily job
│   │   ├── config.py                     # paths, DB URL, CORS, API URLs+auth, goal config
│   │   ├── database.py                   # async engine/session + init_db (create_all only — fresh DB, no ALTER)
│   │   ├── models.py                     # Product (no is_brooklyn; + origin_country), StockSnapshot, ImportLog
│   │   ├── schemas.py                    # Pydantic OUT models (no is_brooklyn/brooklyn_skus/segment; + origin_country)
│   │   ├── seed.py                       # parse xlsx -> Product rows + images; NO snapshot, NO cost
│   │   ├── routers/
│   │   │   ├── __init__.py
│   │   │   ├── products.py               # /api/products (no brooklyn_only filter)
│   │   │   ├── snapshots.py              # /api/snapshots, POST /api/snapshots/import
│   │   │   └── metrics.py               # /api/metrics/{summary,trends,goal-progress}  (no segment)
│   │   └── services/
│   │       ├── __init__.py
│   │       ├── warehouse_api.py          # fetch_stock_data() + fetch_cost_data()  (shared auth/client)
│   │       ├── xlsx_parser.py            # single-sheet parser + image extraction + get_tracked_skus()
│   │       └── snapshot_service.py       # import_from_warehouse_api(): inventory + cost -> Product.cost + snapshot
│   └── tests/
│       ├── __init__.py
│       ├── conftest.py                   # in-memory/temp sqlite session fixture, sample xlsx fixture
│       ├── fixtures/mini.xlsx            # tiny 3-row workbook mirroring the real layout (built in a test-setup step)
│       ├── test_xlsx_parser.py
│       ├── test_warehouse_api.py         # respx-mocked inventory + cost
│       ├── test_snapshot_service.py
│       └── test_metrics_router.py
└── frontend/                             # copy the reference tree, then apply the diffs in Chunk 3
    ├── package.json  vite.config.ts  tsconfig.json  .npmrc  .env  .env.example
    ├── src/
    │   ├── app.html  app.css  app.d.ts
    │   ├── lib/{api.ts, types.ts, utils.ts, i18n.svelte.ts, index.ts}
    │   ├── components/{SummaryCards,ProgressGauge,StockTrendChart,MoversSection,ProductTable,StockHistory,LanguageSwitcher}.svelte
    │   └── routes/{+layout.svelte,+layout.ts,+page.svelte, products/+page.svelte, products/[sku]/+page.svelte}
    └── tests/utils.test.ts               # Vitest for lib/utils.ts
```

**One clear responsibility per file:** `warehouse_api.py` = HTTP only (no DB); `xlsx_parser.py` = file parsing only (no DB, no network); `snapshot_service.py` = orchestration + DB writes; routers = HTTP surface + query assembly; `schemas.py` = wire shapes. Keep this separation — it's what makes the reference testable.

---

## Chunk 1: Backend scaffold, config, data layer

### Task 1: Project + backend scaffold

**Files:**
- Create: `low-turnover-tracker-pfa/Makefile` (copy verbatim from `../low-turnover-tracker/Makefile`)
- Create: `backend/pyproject.toml`
- Create: `backend/.gitignore`
- Create: `backend/.env.example`
- Create: `backend/app/__init__.py` (empty), `backend/app/routers/__init__.py` (empty), `backend/app/services/__init__.py` (empty), `backend/tests/__init__.py` (empty)
- Copy: `产品库存信息.xlsx` → `backend/data/source.xlsx`

- [ ] **Step 1: Copy the Makefile and xlsx**

```bash
cd /Users/hyang/Documents/GitHub/PFA/low-turnover-tracker-pfa
cp ../low-turnover-tracker/Makefile ./Makefile
mkdir -p backend/data backend/app/routers backend/app/services backend/tests
cp "产品库存信息.xlsx" backend/data/source.xlsx
touch backend/app/__init__.py backend/app/routers/__init__.py backend/app/services/__init__.py backend/tests/__init__.py
```

- [ ] **Step 2: Write `backend/pyproject.toml`**

```toml
[project]
name = "low-turnover-tracker-pfa"
version = "0.1.0"
description = "Low-turnover product tracker (PFA consumer goods) backend"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "sqlmodel>=0.0.22",
    "aiosqlite>=0.20",
    "greenlet>=3.0",
    "openpyxl>=3.1",
    "python-multipart>=0.0.9",
    "httpx>=0.27",
    "python-dotenv>=1.0",
    "apscheduler>=3.10",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-asyncio>=0.24",
    "respx>=0.21",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

- [ ] **Step 3: Write `backend/.gitignore`**

```
.venv/
.env
data/*.db
static/images/*
__pycache__/
.pytest_cache/
```

- [ ] **Step 4: Write `backend/.env.example`**

```
# Warehouse APIs — same yunshu-api token works for both endpoints.
WAREHOUSE_INVENTORY_URL=https://bizserv.pfa.com/api/warehouse/inventory
WAREHOUSE_COST_URL=https://bizserv.pfa.com/api/warehouse/cost
WAREHOUSE_API_AUTH=yunshu-api your-token-here

# Value-reduction goal for the dashboard gauge. Leave TARGET at 0 until a real
# number is set — the gauge then just renders 0%.
GOAL_TARGET_VALUE=0
GOAL_DEADLINE=2026-12-31
```

- [ ] **Step 5: Create `backend/.env`** by copying `.env.example` and pasting the real token from `../low-turnover-tracker/backend/.env` (the `WAREHOUSE_API_AUTH` line). Do not commit it.

- [ ] **Step 6: Create the venv and install**

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```
Expected: installs without error; `.venv/bin/pytest --version` prints a version.

- [ ] **Step 7: Commit**

```bash
cd /Users/hyang/Documents/GitHub/PFA/low-turnover-tracker-pfa
git add Makefile backend/pyproject.toml backend/.gitignore backend/.env.example backend/app backend/tests
git commit -m "chore: scaffold low-turnover-tracker-pfa backend"
```

---

### Task 2: `config.py`

**Files:**
- Create: `backend/app/config.py`

- [ ] **Step 1: Write `backend/app/config.py`**

```python
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = BASE_DIR / "data" / "tracker.db"
IMAGES_DIR = BASE_DIR / "static" / "images"
XLSX_PATH = BASE_DIR / "data" / "source.xlsx"

DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"

CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:5175",
    "http://localhost:4173",
]

# Warehouse APIs — one yunshu-api token for both. See the plan's "Context" section.
WAREHOUSE_INVENTORY_URL = os.environ.get(
    "WAREHOUSE_INVENTORY_URL", "https://bizserv.pfa.com/api/warehouse/inventory"
)
WAREHOUSE_COST_URL = os.environ.get(
    "WAREHOUSE_COST_URL", "https://bizserv.pfa.com/api/warehouse/cost"
)
WAREHOUSE_API_AUTH = os.environ.get("WAREHOUSE_API_AUTH")

# Dashboard value-reduction goal. Target 0 == "not set yet" -> gauge renders 0%.
GOAL_TARGET_VALUE = float(os.environ.get("GOAL_TARGET_VALUE", "0") or 0)
GOAL_DEADLINE = os.environ.get("GOAL_DEADLINE", "2026-12-31")
```

- [ ] **Step 2: Smoke-check it imports**

```bash
cd backend && .venv/bin/python -c "from app import config; print(config.XLSX_PATH.exists(), config.WAREHOUSE_COST_URL)"
```
Expected: `True https://bizserv.pfa.com/api/warehouse/cost`

- [ ] **Step 3: Commit**

```bash
git add backend/app/config.py && git commit -m "feat: backend config with dual warehouse API URLs and goal settings"
```

---

### Task 3: `models.py` + `database.py`

**Files:**
- Create: `backend/app/models.py`
- Create: `backend/app/database.py`

- [ ] **Step 1: Write `backend/app/models.py`**

Differences from the reference: `Product` drops `is_brooklyn`, adds `origin_country`. `StockSnapshot` and `ImportLog` are unchanged from the reference.

```python
from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel, Relationship


class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    sku: str = Field(unique=True, index=True)
    # Country of origin from the xlsx 原产地 column (越南 / 中国 / 美国). Display only.
    origin_country: Optional[str] = None
    image_filename: Optional[str] = None

    # Cost is master data maintained by this tracker. us_landing_cost comes from
    # the cost API's cost.msLandingCost; china_fob_cost from cost.originFobCost.
    # The inventory API never returns cost.
    us_landing_cost: Optional[float] = None
    china_fob_cost: Optional[float] = None

    snapshots: list["StockSnapshot"] = Relationship(back_populates="product")


class StockSnapshot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", index=True)
    snapshot_date: date = Field(index=True)
    source: str = Field(default="warehouse_api")

    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None

    ethel_current_stock: Optional[int] = None
    heller_current_stock: Optional[int] = None
    vernon_current_stock: Optional[int] = None
    ethel_expected_stock: Optional[int] = None
    heller_expected_stock: Optional[int] = None
    vernon_expected_stock: Optional[int] = None
    pending_transfer_stock: Optional[int] = None
    in_production_stock: Optional[int] = None
    api_last_updated: Optional[datetime] = None

    product: Optional[Product] = Relationship(back_populates="snapshots")


class ImportLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    import_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str
    snapshot_date: date
    products_imported: int
    status: str = "success"
```

- [ ] **Step 2: Write `backend/app/database.py`**

This is a fresh database — no ALTER-TABLE migration or backfill (delete the reference's `_add_missing_columns` / `_backfill_*` machinery).

```python
from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL, DB_PATH

engine = create_async_engine(DATABASE_URL, echo=False)
async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_session():
    async with async_session() as session:
        yield session
```

- [ ] **Step 3: Verify the schema builds**

```bash
cd backend && .venv/bin/python -c "
import asyncio; from app.database import init_db, engine
from sqlalchemy import text
async def main():
    await init_db()
    async with engine.begin() as c:
        r = await c.execute(text(\"SELECT name FROM sqlite_master WHERE type='table'\"))
        print(sorted(x[0] for x in r.fetchall()))
asyncio.run(main())
"
rm -f backend/data/tracker.db
```
Expected: `['importlog', 'product', 'stocksnapshot']`

- [ ] **Step 4: Commit**

```bash
git add backend/app/models.py backend/app/database.py
git commit -m "feat: data model (Product.origin_country, no segmentation) + fresh-DB init"
```

---

### Task 4: `xlsx_parser.py` — single-sheet parser (TDD)

**Files:**
- Create: `backend/tests/conftest.py`
- Create: `backend/tests/test_xlsx_parser.py`
- Create: `backend/app/services/xlsx_parser.py`

- [ ] **Step 1: Write `backend/tests/conftest.py`** — builds a tiny 3-row workbook that mirrors the real layout, plus a DB session fixture used by later tasks.

```python
import asyncio
from pathlib import Path

import openpyxl
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel


@pytest.fixture
def mini_xlsx(tmp_path: Path) -> Path:
    """A 3-SKU workbook matching 产品库存信息.xlsx: sheet 'Sheet2', headers on
    row 1, data rows 2-4, columns 1..10 (col 2 = SKU, col 10 = 原产地).
    Images are not embedded here — image extraction is covered by a live-file test."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet2"
    ws.append([None, "SKU", "PIC", "US STOCK", "US Landing Cost", "US Stock Value",
               "CHINA STOCK", "China FoB Cost", "China Stock Value", "原产地"])
    ws.append([1, "48261", None, 2238, None, None, 0, None, None, "越南"])
    ws.append([2, "ZY-NEON-REG", None, 23508, None, None, 0, None, None, "美国"])
    ws.append([3, 50001, None, 12687, None, None, 7200, None, None, "中国"])
    path = tmp_path / "mini.xlsx"
    wb.save(path)
    return path


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    maker = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()
```

- [ ] **Step 2: Write the failing test `backend/tests/test_xlsx_parser.py`**

```python
from app.services.xlsx_parser import get_tracked_skus, parse_xlsx


def test_parse_xlsx_reads_sku_and_origin(mini_xlsx):
    records = parse_xlsx(mini_xlsx)
    assert len(records) == 3
    by_sku = {r.sku: r for r in records}
    assert set(by_sku) == {"48261", "ZY-NEON-REG", "50001"}
    assert by_sku["48261"].origin_country == "越南"
    assert by_sku["50001"].origin_country == "中国"
    # numeric SKU coerced to a stripped string
    assert isinstance(by_sku["50001"].sku, str)


def test_parse_xlsx_ignores_xlsx_stock_and_cost(mini_xlsx):
    # The xlsx's stock/cost columns are never trusted — records carry no stock.
    rec = next(r for r in parse_xlsx(mini_xlsx) if r.sku == "48261")
    assert not hasattr(rec, "us_stock") or rec.us_stock is None


def test_get_tracked_skus_returns_plain_list(mini_xlsx):
    skus = get_tracked_skus(mini_xlsx)
    assert skus == ["48261", "ZY-NEON-REG", "50001"]
```

- [ ] **Step 3: Run it — expect failure**

```bash
cd backend && .venv/bin/pytest tests/test_xlsx_parser.py -v
```
Expected: FAIL — `ModuleNotFoundError: app.services.xlsx_parser` (or `ImportError`).

- [ ] **Step 4: Write `backend/app/services/xlsx_parser.py`**

```python
"""Parse 产品库存信息.xlsx.

The file has ONE sheet ('Sheet2'), data rows 2..543. Only these are used:
  - column 2  -> SKU (str, stripped)
  - column 10 -> 原产地 / origin country (display only)
  - embedded images -> per-SKU product photo
Stock and cost columns in the xlsx are ignored (unreliable manual count; cost
comes from the cost API).
"""

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET

import openpyxl

SHEET_NAME = "Sheet2"
FIRST_DATA_ROW = 2
COL_SKU = 2
COL_ORIGIN = 10

_NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


@dataclass
class SkuRecord:
    sku: str
    origin_country: Optional[str] = None


def _iter_data_rows(ws):
    for row in range(FIRST_DATA_ROW, ws.max_row + 1):
        raw = ws.cell(row=row, column=COL_SKU).value
        if raw is None:
            continue
        sku = str(raw).strip()
        if not sku:
            continue
        origin = ws.cell(row=row, column=COL_ORIGIN).value
        origin = str(origin).strip() if origin not in (None, "") else None
        yield row, sku, origin


def parse_xlsx(xlsx_path: Path) -> list[SkuRecord]:
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True, read_only=True)
    try:
        ws = wb[SHEET_NAME]
        out: list[SkuRecord] = []
        seen: set[str] = set()
        for _row, sku, origin in _iter_data_rows(ws):
            if sku in seen:
                continue
            seen.add(sku)
            out.append(SkuRecord(sku=sku, origin_country=origin))
        return out
    finally:
        wb.close()


def get_tracked_skus(xlsx_path: Path) -> list[str]:
    """Canonical roster: the SKU column of the source xlsx, in file order.

    The warehouse refresh queries exactly this list every run — never the DB.
    Add a row to the xlsx to start tracking a new SKU.
    """
    return [r.sku for r in parse_xlsx(xlsx_path)]


def _row_to_image(xlsx_path: Path) -> dict[int, str]:
    """Map 1-based worksheet row -> 'xl/media/imageN.jpeg' via drawing1.xml."""
    row_img: dict[int, str] = {}
    with zipfile.ZipFile(xlsx_path) as zf:
        names = set(zf.namelist())
        drawing = "xl/drawings/drawing1.xml"
        rels = "xl/drawings/_rels/drawing1.xml.rels"
        if drawing not in names or rels not in names:
            return row_img
        rid_to_target: dict[str, str] = {}
        for rel in ET.fromstring(zf.read(rels)):
            rid = rel.get("Id", "")
            target = rel.get("Target", "")
            # e.g. "../media/image1.jpeg" -> "xl/media/image1.jpeg"
            target = target.replace("../", "xl/")
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")
            rid_to_target[rid] = target
        root = ET.fromstring(zf.read(drawing))
        for anchor in root.findall(".//xdr:twoCellAnchor", _NS) + root.findall(
            ".//xdr:oneCellAnchor", _NS
        ):
            frm = anchor.find("xdr:from", _NS)
            if frm is None:
                continue
            row_el = frm.find("xdr:row", _NS)
            blip = anchor.find(".//a:blip", _NS)
            if row_el is None or blip is None:
                continue
            embed = blip.get(f"{{{_NS['r']}}}embed")
            target = rid_to_target.get(embed)
            if target and target in names:
                row_img[int(row_el.text) + 1] = target
    return row_img


def map_images_to_skus(xlsx_path: Path, output_dir: Path) -> dict[str, str]:
    """Extract each product image to output_dir; return {sku: filename}."""
    row_img = _row_to_image(xlsx_path)
    if not row_img:
        return {}
    output_dir.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True, read_only=True)
    sku_to_file: dict[str, str] = {}
    try:
        ws = wb[SHEET_NAME]
        row_sku = {row: sku for row, sku, _ in _iter_data_rows(ws)}
    finally:
        wb.close()
    with zipfile.ZipFile(xlsx_path) as zf:
        for row, target in row_img.items():
            sku = row_sku.get(row)
            if not sku:
                continue
            ext = Path(target).suffix or ".jpeg"
            filename = f"{_safe(sku)}{ext}"
            (output_dir / filename).write_bytes(zf.read(target))
            sku_to_file[sku] = filename
    return sku_to_file


def _safe(sku: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in sku)
```

- [ ] **Step 5: Run the parser tests — expect PASS**

```bash
cd backend && .venv/bin/pytest tests/test_xlsx_parser.py -v
```
Expected: 3 passed.

- [ ] **Step 6: Add a live-file image-extraction check** (integration; uses the real `data/source.xlsx`). Append to `test_xlsx_parser.py`:

```python
from pathlib import Path
import pytest
from app.config import XLSX_PATH
from app.services.xlsx_parser import get_tracked_skus, map_images_to_skus


@pytest.mark.skipif(not XLSX_PATH.exists(), reason="source.xlsx not present")
def test_live_roster_and_images(tmp_path):
    skus = get_tracked_skus(XLSX_PATH)
    assert len(skus) == 542
    assert "48261" in skus and "ZY-TL-WQ-15TR" in skus
    images = map_images_to_skus(XLSX_PATH, tmp_path)
    assert len(images) >= 500          # ~540 embedded
    for name in list(images.values())[:5]:
        assert (tmp_path / name).stat().st_size > 0
```

```bash
cd backend && .venv/bin/pytest tests/test_xlsx_parser.py -v
```
Expected: 4 passed. If the SKU count differs from 542, STOP and reconcile with the source file before continuing.

- [ ] **Step 7: Commit**

```bash
git add backend/tests/conftest.py backend/tests/test_xlsx_parser.py backend/app/services/xlsx_parser.py
git commit -m "feat: single-sheet xlsx parser + image extraction (TDD)"
```

---

### Task 5: `warehouse_api.py` — inventory + cost clients (TDD)

**Files:**
- Create: `backend/tests/test_warehouse_api.py`
- Create: `backend/app/services/warehouse_api.py`

- [ ] **Step 1: Write the failing test `backend/tests/test_warehouse_api.py`**

```python
import httpx
import pytest
import respx

from app.services import warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


@respx.mock
async def test_fetch_stock_data_returns_data_list():
    respx.post(INV).mock(return_value=httpx.Response(200, json={
        "success": True, "errorCode": "", "message": "",
        "data": [{"sku": "48261", "usStock": {"ethelCurrentStock": 10},
                  "originStock": {"pendingTransferStock": 5}, "skuNotExist": False,
                  "lastUpdated": "2026-08-29T07:45:55.048+08:00"}],
    }))
    out = await warehouse_api.fetch_stock_data(["48261"])
    assert out[0]["sku"] == "48261"
    sent = respx.calls.last.request
    assert sent.headers["authorization"] == "yunshu-api testtoken"


@respx.mock
async def test_fetch_cost_data_returns_data_list():
    respx.post(COST).mock(return_value=httpx.Response(200, json={
        "success": True, "errorCode": "", "message": "",
        "data": [{"sku": "10810",
                  "cost": {"msLandingCost": 0.5538, "mtLandingCost": 0.5825, "originFobCost": 0.448},
                  "currency": "USD", "skuNotExist": False,
                  "lastUpdated": "2026-08-29T07:45:47.182+08:00"}],
    }))
    out = await warehouse_api.fetch_cost_data(["10810"])
    assert out[0]["cost"]["msLandingCost"] == 0.5538


@respx.mock
async def test_api_error_raises():
    respx.post(COST).mock(return_value=httpx.Response(200, json={
        "success": False, "errorCode": "BAD", "message": "nope", "data": []}))
    with pytest.raises(warehouse_api.WarehouseAPIError):
        await warehouse_api.fetch_cost_data(["x"])


async def test_missing_auth_raises(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", None)
    with pytest.raises(warehouse_api.WarehouseAPIError):
        await warehouse_api.fetch_stock_data(["x"])
```

- [ ] **Step 2: Run — expect failure**

```bash
cd backend && .venv/bin/pytest tests/test_warehouse_api.py -v
```
Expected: FAIL (module missing).

- [ ] **Step 3: Write `backend/app/services/warehouse_api.py`**

```python
"""HTTP clients for the PFA warehouse inventory and cost APIs.

Both share one 'yunshu-api <token>' Authorization header (WAREHOUSE_API_AUTH,
from backend/.env). This module does HTTP only — no DB, no business logic.
"""

from typing import Optional

import httpx

from app.config import (
    WAREHOUSE_API_AUTH,
    WAREHOUSE_COST_URL,
    WAREHOUSE_INVENTORY_URL,
)


class WarehouseAPIError(Exception):
    pass


async def _post(url: str, sku_list: Optional[list[str]]) -> list[dict]:
    if not WAREHOUSE_API_AUTH:
        raise WarehouseAPIError("WAREHOUSE_API_AUTH is not configured (set it in backend/.env)")
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            url,
            headers={"Authorization": WAREHOUSE_API_AUTH},
            json={"skuList": sku_list or []},
        )
        resp.raise_for_status()
        payload = resp.json()
    if not payload.get("success"):
        raise WarehouseAPIError(
            f"{payload.get('errorCode', 'UNKNOWN_ERROR')}: {payload.get('message', '')}"
        )
    return payload.get("data", [])


async def fetch_stock_data(sku_list: Optional[list[str]] = None) -> list[dict]:
    return await _post(WAREHOUSE_INVENTORY_URL, sku_list)


async def fetch_cost_data(sku_list: Optional[list[str]] = None) -> list[dict]:
    return await _post(WAREHOUSE_COST_URL, sku_list)
```

> Note: the test patches `warehouse_api.WAREHOUSE_API_AUTH`, but `_post` reads the module global directly, so `monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", ...)` works. Keep the `from app.config import ...` style (not `import app.config`) so the name lives on this module for patching.

- [ ] **Step 4: Run — expect PASS**

```bash
cd backend && .venv/bin/pytest tests/test_warehouse_api.py -v
```
Expected: 5 passed.

- [ ] **Step 5: Optional live smoke test** (network; not part of the suite). Confirm both endpoints still answer:

```bash
cd backend && .venv/bin/python -c "
import asyncio
from app.services.warehouse_api import fetch_stock_data, fetch_cost_data
async def m():
    print((await fetch_stock_data(['48261']))[0]['usStock'])
    print((await fetch_cost_data(['48261']))[0]['cost'])
asyncio.run(m())
"
```
Expected: prints a `usStock` dict and a `cost` dict with `msLandingCost` / `originFobCost`.

- [ ] **Step 6: Commit**

```bash
git add backend/tests/test_warehouse_api.py backend/app/services/warehouse_api.py
git commit -m "feat: warehouse inventory + cost API clients (TDD)"
```

---

### Task 6: `snapshot_service.import_from_warehouse_api` — inventory + cost → Product cost + snapshot (TDD)

**Files:**
- Create: `backend/tests/test_snapshot_service.py`
- Create: `backend/app/services/snapshot_service.py`

- [ ] **Step 1: Write the failing test `backend/tests/test_snapshot_service.py`**

```python
from datetime import date

import httpx
import pytest
import respx
from sqlmodel import select

from app.models import ImportLog, Product, StockSnapshot
from app.services import snapshot_service, warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


def _inv(*skus):
    return {"success": True, "errorCode": "", "message": "", "data": [
        {"sku": s, "usStock": {"ethelCurrentStock": 100, "hellerCurrentStock": 0,
                               "vernonCurrentStock": 20, "ethelExpectedStock": 0,
                               "hellerExpectedStock": 0, "vernonExpectedStock": 5},
         "originStock": {"pendingTransferStock": 30, "inProductionStock": 0},
         "skuNotExist": False, "lastUpdated": "2026-08-29T07:45:55.048+08:00"}
        for s in skus]}


def _cost(*skus):
    return {"success": True, "errorCode": "", "message": "", "data": [
        {"sku": s, "cost": {"msLandingCost": 2.0, "mtLandingCost": 3.0, "originFobCost": 1.5},
         "currency": "USD", "skuNotExist": False,
         "lastUpdated": "2026-08-29T07:45:47.182+08:00"}
        for s in skus]}


@respx.mock
async def test_import_creates_snapshot_and_sets_cost_from_cost_api(session):
    session.add(Product(sku="48261", origin_country="越南"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))

    result = await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])

    assert result["products_imported"] == 1
    prod = (await session.execute(select(Product).where(Product.sku == "48261"))).scalars().one()
    assert prod.us_landing_cost == 2.0        # msLandingCost
    assert prod.china_fob_cost == 1.5         # originFobCost
    snap = (await session.execute(select(StockSnapshot))).scalars().one()
    assert snap.source == "warehouse_api"
    assert snap.snapshot_date == date.today()
    assert snap.us_stock == 120               # 100 + 0 + 20
    assert snap.china_stock == 30             # 30 + 0
    assert snap.us_stock_value == 240.0       # 120 * 2.0
    assert snap.china_stock_value == 45.0     # 30 * 1.5
    assert snap.ethel_current_stock == 100 and snap.vernon_expected_stock == 5
    assert (await session.execute(select(ImportLog))).scalars().one().source == "warehouse_api"


@respx.mock
async def test_import_is_idempotent_per_day(session):
    session.add(Product(sku="48261"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    snaps = (await session.execute(select(StockSnapshot))).scalars().all()
    assert len(snaps) == 1


@respx.mock
async def test_sku_not_found_is_reported_not_fatal(session):
    session.add(Product(sku="48261"))
    await session.commit()
    inv = _inv("48261")
    inv["data"].append({"sku": "NOPE", "skuNotExist": True})
    respx.post(INV).mock(return_value=httpx.Response(200, json=inv))
    respx.post(COST).mock(return_value=httpx.Response(200, json=_cost("48261")))
    result = await snapshot_service.import_from_warehouse_api(session, sku_list=["48261", "NOPE"])
    assert result["skus_not_found"] == ["NOPE"]
    assert result["status"] == "partial_success"


@respx.mock
async def test_missing_cost_leaves_value_null(session):
    session.add(Product(sku="48261"))
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json=_inv("48261")))
    respx.post(COST).mock(return_value=httpx.Response(200, json={"success": True, "data": []}))
    await snapshot_service.import_from_warehouse_api(session, sku_list=["48261"])
    snap = (await session.execute(select(StockSnapshot))).scalars().one()
    assert snap.us_stock == 120
    assert snap.us_stock_value is None and snap.china_stock_value is None
```

- [ ] **Step 2: Run — expect failure**

```bash
cd backend && .venv/bin/pytest tests/test_snapshot_service.py -v
```
Expected: FAIL (module missing).

- [ ] **Step 3: Write `backend/app/services/snapshot_service.py`**

```python
"""Orchestrates a warehouse refresh: pull stock + cost, update Product cost
(master data), write one StockSnapshot per SKU for today.

Only source='warehouse_api' snapshots represent real stock. The xlsx's stock
columns are never used. Cost lives on Product: us_landing_cost = cost API
msLandingCost, china_fob_cost = cost API originFobCost.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import XLSX_PATH
from app.models import ImportLog, Product, StockSnapshot
from app.services import warehouse_api
from app.services.xlsx_parser import get_tracked_skus


def _sum_ints(*values: Optional[int]) -> Optional[int]:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_api_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _cost_by_sku(cost_items: list[dict]) -> dict[str, tuple[Optional[float], Optional[float]]]:
    """{sku: (msLandingCost, originFobCost)} for SKUs the cost API knows."""
    out: dict[str, tuple[Optional[float], Optional[float]]] = {}
    for item in cost_items:
        if item.get("skuNotExist"):
            continue
        c = item.get("cost") or {}
        out[item["sku"]] = (_num(c.get("msLandingCost")), _num(c.get("originFobCost")))
    return out


async def import_from_warehouse_api(
    session: AsyncSession, sku_list: Optional[list[str]] = None
) -> dict:
    if sku_list is None:
        sku_list = get_tracked_skus(XLSX_PATH)

    stock_items = await warehouse_api.fetch_stock_data(sku_list)
    cost_items = await warehouse_api.fetch_cost_data(sku_list)
    cost_map = _cost_by_sku(cost_items)

    today = date.today()
    products_created = 0
    products_imported = 0
    skus_not_found: list[str] = []

    for item in stock_items:
        sku = item["sku"]
        if item.get("skuNotExist"):
            skus_not_found.append(sku)
            continue

        product = (
            await session.execute(select(Product).where(Product.sku == sku))
        ).scalars().first()
        if product is None:
            product = Product(sku=sku)
            session.add(product)
            await session.flush()
            products_created += 1

        # Refresh cost master data from the cost API (only if it knows the SKU).
        if sku in cost_map:
            ms_cost, origin_cost = cost_map[sku]
            if ms_cost is not None:
                product.us_landing_cost = ms_cost
            if origin_cost is not None:
                product.china_fob_cost = origin_cost

        us = item.get("usStock", {}) or {}
        origin = item.get("originStock", {}) or {}
        ethel_cur = us.get("ethelCurrentStock")
        heller_cur = us.get("hellerCurrentStock")
        vernon_cur = us.get("vernonCurrentStock")
        pending = origin.get("pendingTransferStock")
        in_production = origin.get("inProductionStock")

        us_stock = _sum_ints(ethel_cur, heller_cur, vernon_cur)
        china_stock = _sum_ints(pending, in_production)
        us_cost = product.us_landing_cost
        cn_cost = product.china_fob_cost

        snapshot = (
            await session.execute(
                select(StockSnapshot).where(
                    StockSnapshot.product_id == product.id,
                    StockSnapshot.snapshot_date == today,
                    StockSnapshot.source == "warehouse_api",
                )
            )
        ).scalars().first()
        if snapshot is None:
            snapshot = StockSnapshot(product_id=product.id, snapshot_date=today)
            session.add(snapshot)

        snapshot.source = "warehouse_api"
        snapshot.us_stock = us_stock
        snapshot.us_landing_cost = us_cost
        snapshot.us_stock_value = (
            round(us_stock * us_cost, 2)
            if us_stock is not None and us_cost is not None
            else None
        )
        snapshot.china_stock = china_stock
        snapshot.china_fob_cost = cn_cost
        snapshot.china_stock_value = (
            round(china_stock * cn_cost, 2)
            if china_stock is not None and cn_cost is not None
            else None
        )
        snapshot.ethel_current_stock = ethel_cur
        snapshot.heller_current_stock = heller_cur
        snapshot.vernon_current_stock = vernon_cur
        snapshot.ethel_expected_stock = us.get("ethelExpectedStock")
        snapshot.heller_expected_stock = us.get("hellerExpectedStock")
        snapshot.vernon_expected_stock = us.get("vernonExpectedStock")
        snapshot.pending_transfer_stock = pending
        snapshot.in_production_stock = in_production
        snapshot.api_last_updated = _parse_api_datetime(item.get("lastUpdated"))

        products_imported += 1

    status = "success" if not skus_not_found else "partial_success"
    session.add(
        ImportLog(
            source="warehouse_api",
            snapshot_date=today,
            products_imported=products_imported,
            status=status,
        )
    )
    await session.commit()

    return {
        "status": status,
        "snapshot_date": today,
        "products_imported": products_imported,
        "products_created": products_created,
        "skus_not_found": skus_not_found,
    }
```

- [ ] **Step 4: Run — expect PASS**

```bash
cd backend && .venv/bin/pytest tests/test_snapshot_service.py -v
```
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/tests/test_snapshot_service.py backend/app/services/snapshot_service.py
git commit -m "feat: warehouse refresh writes cost (from cost API) + daily snapshot (TDD)"
```

---

### Task 7: `schemas.py`

**Files:**
- Create: `backend/app/schemas.py`

- [ ] **Step 1: Write `backend/app/schemas.py`** — the reference's, minus segment/Brooklyn, plus `origin_country`.

```python
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    snapshot_date: date
    source: str
    us_stock: Optional[int] = None
    us_landing_cost: Optional[float] = None
    us_stock_value: Optional[float] = None
    china_stock: Optional[int] = None
    china_fob_cost: Optional[float] = None
    china_stock_value: Optional[float] = None

    ethel_current_stock: Optional[int] = None
    heller_current_stock: Optional[int] = None
    vernon_current_stock: Optional[int] = None
    ethel_expected_stock: Optional[int] = None
    heller_expected_stock: Optional[int] = None
    vernon_expected_stock: Optional[int] = None
    pending_transfer_stock: Optional[int] = None
    in_production_stock: Optional[int] = None
    api_last_updated: Optional[datetime] = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    origin_country: Optional[str] = None
    image_filename: Optional[str] = None
    latest_snapshot: Optional[SnapshotOut] = None
    previous_snapshot: Optional[SnapshotOut] = None
    baseline_snapshot: Optional[SnapshotOut] = None


class ProductDetail(ProductOut):
    snapshots: list[SnapshotOut] = []


class SnapshotDateOut(BaseModel):
    snapshot_date: date
    count: int


class SummaryOut(BaseModel):
    total_skus: int
    total_us_stock: int
    total_us_value: float
    total_china_stock: int
    total_china_value: float
    total_stock: int
    total_value: float
    last_refreshed_at: Optional[datetime] = None


class TrendPoint(BaseModel):
    snapshot_date: date
    total_us_stock: int
    total_us_value: float
    total_china_stock: int
    total_china_value: float


class GoalProgress(BaseModel):
    initial_value: float
    current_value: float
    target_value: float
    deadline: str
    value_reduction_pct: float


class ImportRequest(BaseModel):
    sku_list: Optional[list[str]] = None


class ImportResult(BaseModel):
    status: str
    snapshot_date: date
    products_imported: int
    products_created: int
    skus_not_found: list[str] = []
```

- [ ] **Step 2: Commit**

```bash
git add backend/app/schemas.py && git commit -m "feat: response schemas (origin_country, no segment)"
```

---

### Task 8: routers — `products.py`, `snapshots.py`, `metrics.py`

**Files:**
- Create: `backend/app/routers/products.py`
- Create: `backend/app/routers/snapshots.py`
- Create: `backend/app/routers/metrics.py`

- [ ] **Step 1: Write `backend/app/routers/products.py`** — reference's, minus `brooklyn_only`, plus `origin_country` in the response objects.

```python
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import IMAGES_DIR
from app.database import get_session
from app.models import Product, StockSnapshot
from app.schemas import ProductOut, ProductDetail, SnapshotOut

router = APIRouter(prefix="/api/products", tags=["products"])

_REAL_STOCK_SOURCE = "warehouse_api"


async def _snaps(session: AsyncSession, product_id: int) -> list[StockSnapshot]:
    stmt = (
        select(StockSnapshot)
        .where(
            StockSnapshot.product_id == product_id,
            StockSnapshot.source == _REAL_STOCK_SOURCE,
        )
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


@router.get("", response_model=list[ProductOut])
async def list_products(
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Product)
    if search:
        stmt = stmt.where(Product.sku.ilike(f"%{search}%"))
    stmt = stmt.order_by(Product.sku if sort_by == "sku" else Product.id)

    products = (await session.execute(stmt)).scalars().all()
    out = []
    for p in products:
        snaps = await _snaps(session, p.id)
        out.append(
            ProductOut(
                id=p.id,
                sku=p.sku,
                origin_country=p.origin_country,
                image_filename=p.image_filename,
                baseline_snapshot=SnapshotOut.model_validate(snaps[0]) if snaps else None,
                latest_snapshot=SnapshotOut.model_validate(snaps[-1]) if snaps else None,
                previous_snapshot=SnapshotOut.model_validate(snaps[-2]) if len(snaps) >= 2 else None,
            )
        )
    return out


@router.get("/{sku}", response_model=ProductDetail)
async def get_product(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    snaps = await _snaps(session, product.id)
    return ProductDetail(
        id=product.id,
        sku=product.sku,
        origin_country=product.origin_country,
        image_filename=product.image_filename,
        latest_snapshot=SnapshotOut.model_validate(snaps[-1]) if snaps else None,
        snapshots=[SnapshotOut.model_validate(s) for s in snaps],
    )


@router.get("/{sku}/history", response_model=list[SnapshotOut])
async def get_product_history(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return [SnapshotOut.model_validate(s) for s in await _snaps(session, product.id)]


@router.get("/{sku}/image")
async def get_product_image(sku: str, session: AsyncSession = Depends(get_session)):
    product = (await session.execute(select(Product).where(Product.sku == sku))).scalars().first()
    if not product or not product.image_filename:
        raise HTTPException(status_code=404, detail="Image not found")
    image_path = IMAGES_DIR / product.image_filename
    if not image_path.exists():
        raise HTTPException(status_code=404, detail="Image file not found")
    return FileResponse(image_path)
```

- [ ] **Step 2: Write `backend/app/routers/snapshots.py`** — same as reference (it has no segment logic).

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.models import StockSnapshot
from app.schemas import ImportRequest, ImportResult, SnapshotDateOut
from app.services.snapshot_service import import_from_warehouse_api
from app.services.warehouse_api import WarehouseAPIError

router = APIRouter(prefix="/api/snapshots", tags=["snapshots"])


@router.get("", response_model=list[SnapshotDateOut])
async def list_snapshot_dates(session: AsyncSession = Depends(get_session)):
    stmt = (
        select(StockSnapshot.snapshot_date, func.count().label("count"))
        .group_by(StockSnapshot.snapshot_date)
        .order_by(StockSnapshot.snapshot_date.desc())
    )
    result = await session.execute(stmt)
    return [SnapshotDateOut(snapshot_date=row[0], count=row[1]) for row in result.all()]


@router.post("/import", response_model=ImportResult)
async def trigger_warehouse_import(
    payload: ImportRequest = ImportRequest(),
    session: AsyncSession = Depends(get_session),
):
    try:
        result = await import_from_warehouse_api(session, sku_list=payload.sku_list)
    except WarehouseAPIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return ImportResult(**result)
```

- [ ] **Step 3: Write `backend/app/routers/metrics.py`** — reference's, with `segment` removed and goal from config.

```python
from datetime import timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import GOAL_DEADLINE, GOAL_TARGET_VALUE
from app.database import get_session
from app.models import ImportLog, Product, StockSnapshot
from app.schemas import SummaryOut, TrendPoint, GoalProgress

router = APIRouter(prefix="/api/metrics", tags=["metrics"])

_REAL_STOCK_SOURCE = "warehouse_api"


async def _get_last_refreshed_at(session: AsyncSession):
    stmt = select(func.max(ImportLog.import_date)).where(ImportLog.source == _REAL_STOCK_SOURCE)
    last = (await session.execute(stmt)).scalar()
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last


@router.get("/summary", response_model=SummaryOut)
async def get_summary(session: AsyncSession = Depends(get_session)):
    latest_date = (
        await session.execute(
            select(func.max(StockSnapshot.snapshot_date)).where(
                StockSnapshot.source == _REAL_STOCK_SOURCE
            )
        )
    ).scalar()

    total_skus = (await session.execute(select(func.count()).select_from(Product))).scalar()

    if latest_date is None:
        return SummaryOut(
            total_skus=total_skus,
            total_us_stock=0, total_us_value=0.0,
            total_china_stock=0, total_china_value=0.0,
            total_stock=0, total_value=0.0,
            last_refreshed_at=await _get_last_refreshed_at(session),
        )

    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(StockSnapshot.us_stock), 0),
                func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0),
                func.coalesce(func.sum(StockSnapshot.china_stock), 0),
                func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
            ).where(
                StockSnapshot.snapshot_date == latest_date,
                StockSnapshot.source == _REAL_STOCK_SOURCE,
            )
        )
    ).one()
    us_stock, us_value, cn_stock, cn_value = int(row[0]), float(row[1]), int(row[2]), float(row[3])

    return SummaryOut(
        total_skus=total_skus,
        total_us_stock=us_stock, total_us_value=us_value,
        total_china_stock=cn_stock, total_china_value=cn_value,
        total_stock=us_stock + cn_stock, total_value=us_value + cn_value,
        last_refreshed_at=await _get_last_refreshed_at(session),
    )


@router.get("/trends", response_model=list[TrendPoint])
async def get_trends(session: AsyncSession = Depends(get_session)):
    stmt = (
        select(
            StockSnapshot.snapshot_date,
            func.coalesce(func.sum(StockSnapshot.us_stock), 0),
            func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0),
            func.coalesce(func.sum(StockSnapshot.china_stock), 0),
            func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0),
        )
        .where(StockSnapshot.source == _REAL_STOCK_SOURCE)
        .group_by(StockSnapshot.snapshot_date)
        .order_by(StockSnapshot.snapshot_date.asc())
    )
    result = await session.execute(stmt)
    return [
        TrendPoint(
            snapshot_date=row[0],
            total_us_stock=int(row[1]), total_us_value=float(row[2]),
            total_china_stock=int(row[3]), total_china_value=float(row[4]),
        )
        for row in result.all()
    ]


@router.get("/goal-progress", response_model=GoalProgress)
async def get_goal_progress(session: AsyncSession = Depends(get_session)):
    first_date, latest_date = (
        await session.execute(
            select(
                func.min(StockSnapshot.snapshot_date),
                func.max(StockSnapshot.snapshot_date),
            ).where(StockSnapshot.source == _REAL_STOCK_SOURCE)
        )
    ).one()

    if first_date is None:
        return GoalProgress(
            initial_value=0.0, current_value=0.0,
            target_value=GOAL_TARGET_VALUE, deadline=GOAL_DEADLINE,
            value_reduction_pct=0.0,
        )

    async def _total_value(snap_date):
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(StockSnapshot.us_stock_value), 0.0)
                    + func.coalesce(func.sum(StockSnapshot.china_stock_value), 0.0)
                ).where(
                    StockSnapshot.snapshot_date == snap_date,
                    StockSnapshot.source == _REAL_STOCK_SOURCE,
                )
            )
        ).one()
        return float(row[0])

    initial_value = await _total_value(first_date)
    current_value = await _total_value(latest_date)

    needed = initial_value - GOAL_TARGET_VALUE
    achieved = initial_value - current_value
    pct = (achieved / needed * 100) if needed > 0 else 0.0

    return GoalProgress(
        initial_value=round(initial_value, 2),
        current_value=round(current_value, 2),
        target_value=GOAL_TARGET_VALUE,
        deadline=GOAL_DEADLINE,
        value_reduction_pct=round(pct, 2),
    )
```

> Note the deliberate change from the reference: when `needed <= 0` (target unset / above current), `pct = 0.0`, not `100.0` — a placeholder target must not read as "goal met".

- [ ] **Step 4: Commit**

```bash
git add backend/app/routers
git commit -m "feat: product/snapshot/metrics routers (no segmentation, config-driven goal)"
```

---

### Task 9: `seed.py` + `main.py`, then wire an integration test

**Files:**
- Create: `backend/app/seed.py`
- Create: `backend/app/main.py`
- Create: `backend/tests/test_metrics_router.py`

- [ ] **Step 1: Write `backend/app/seed.py`**

```python
"""Seed the Product roster (SKU, origin country, image) from data/source.xlsx.

No StockSnapshot and no cost are written here — stock comes from the inventory
API and cost from the cost API on the first refresh.
"""

import asyncio

from sqlmodel import select

from app.config import IMAGES_DIR, XLSX_PATH
from app.database import async_session, init_db
from app.models import Product
from app.services.xlsx_parser import map_images_to_skus, parse_xlsx


async def seed():
    await init_db()
    async with async_session() as session:
        if (await session.execute(select(Product))).scalars().first() is not None:
            print("Database already seeded. Delete data/tracker.db to re-seed.")
            return

    records = parse_xlsx(XLSX_PATH)
    print(f"Parsed {len(records)} SKU records")
    sku_images = map_images_to_skus(XLSX_PATH, IMAGES_DIR)
    print(f"Extracted {len(sku_images)} images")

    async with async_session() as session:
        for rec in records:
            session.add(
                Product(
                    sku=rec.sku,
                    origin_country=rec.origin_country,
                    image_filename=sku_images.get(rec.sku),
                )
            )
        await session.commit()
    print(f"Seeded {len(records)} products. Run a warehouse refresh for the first snapshot.")


if __name__ == "__main__":
    asyncio.run(seed())
```

- [ ] **Step 2: Write `backend/app/main.py`** — reference's, with imports adjusted (`import_from_warehouse_api` unchanged signature) and CORS from config.

```python
import logging
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import CORS_ORIGINS, IMAGES_DIR
from app.database import async_session, init_db
from app.routers import metrics, products, snapshots
from app.services.snapshot_service import import_from_warehouse_api

logger = logging.getLogger("app.scheduler")
scheduler = AsyncIOScheduler()


async def _scheduled_warehouse_refresh():
    async with async_session() as session:
        try:
            logger.info("Scheduled warehouse refresh: %s", await import_from_warehouse_api(session))
        except Exception:
            logger.exception("Scheduled warehouse refresh failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    scheduler.add_job(
        _scheduled_warehouse_refresh,
        CronTrigger(hour=8, minute=0, timezone=ZoneInfo("America/Los_Angeles")),
        id="daily_warehouse_refresh",
        misfire_grace_time=3600,
    )
    scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(title="Low-Turnover Product Tracker (PFA)", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(products.router)
app.include_router(snapshots.router)
app.include_router(metrics.router)

IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(IMAGES_DIR.parent)), name="static")


@app.get("/api/health")
async def health():
    return {"status": "ok"}
```

- [ ] **Step 3: Write `backend/tests/test_metrics_router.py`** — end-to-end via ASGI transport, APIs mocked.

```python
import httpx
import pytest
import respx
from httpx import ASGITransport

from app.database import get_session
from app.main import app
from app.models import Product
from app.services import warehouse_api

INV = warehouse_api.WAREHOUSE_INVENTORY_URL
COST = warehouse_api.WAREHOUSE_COST_URL


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    transport = ASGITransport(app=app)
    yield httpx.AsyncClient(transport=transport, base_url="http://test")
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(warehouse_api, "WAREHOUSE_API_AUTH", "yunshu-api testtoken")


@respx.mock
async def test_summary_and_products_after_import(client, session):
    session.add_all([Product(sku="A", origin_country="中国"), Product(sku="B", origin_country="越南")])
    await session.commit()
    respx.post(INV).mock(return_value=httpx.Response(200, json={"success": True, "data": [
        {"sku": "A", "usStock": {"ethelCurrentStock": 10, "hellerCurrentStock": 0, "vernonCurrentStock": 0},
         "originStock": {"pendingTransferStock": 0, "inProductionStock": 0}, "skuNotExist": False,
         "lastUpdated": "2026-08-29T00:00:00+08:00"},
        {"sku": "B", "usStock": {"ethelCurrentStock": 4, "hellerCurrentStock": 0, "vernonCurrentStock": 0},
         "originStock": {"pendingTransferStock": 2, "inProductionStock": 0}, "skuNotExist": False,
         "lastUpdated": "2026-08-29T00:00:00+08:00"},
    ]}))
    respx.post(COST).mock(return_value=httpx.Response(200, json={"success": True, "data": [
        {"sku": "A", "cost": {"msLandingCost": 1.0, "mtLandingCost": 9, "originFobCost": 0.5}, "skuNotExist": False},
        {"sku": "B", "cost": {"msLandingCost": 2.0, "mtLandingCost": 9, "originFobCost": 1.0}, "skuNotExist": False},
    ]}))

    async with client:
        r = await client.post("/api/snapshots/import", json={"sku_list": ["A", "B"]})
        assert r.status_code == 200, r.text

        s = (await client.get("/api/metrics/summary")).json()
        assert s["total_skus"] == 2
        assert s["total_us_stock"] == 14
        assert s["total_us_value"] == 10 * 1.0 + 4 * 2.0
        assert s["total_china_value"] == 2 * 1.0

        prods = (await client.get("/api/products")).json()
        assert {p["sku"] for p in prods} == {"A", "B"}
        assert next(p for p in prods if p["sku"] == "A")["origin_country"] == "中国"

        g = (await client.get("/api/metrics/goal-progress")).json()
        assert g["target_value"] == 0.0 and g["value_reduction_pct"] == 0.0
```

- [ ] **Step 4: Run the full backend suite**

```bash
cd backend && .venv/bin/pytest -v
```
Expected: all tests pass (parser 4, warehouse_api 5, snapshot_service 4, metrics_router 1).

- [ ] **Step 5: Seed against the real file and eyeball it**

```bash
cd backend && rm -f data/tracker.db && .venv/bin/python -m app.seed
.venv/bin/python -c "
import asyncio
from sqlalchemy import text
from app.database import engine
async def m():
    async with engine.begin() as c:
        n = (await c.execute(text('SELECT count(*) FROM product'))).scalar()
        img = (await c.execute(text('SELECT count(*) FROM product WHERE image_filename IS NOT NULL'))).scalar()
        oc = (await c.execute(text('SELECT origin_country, count(*) FROM product GROUP BY origin_country'))).fetchall()
    print('products', n, 'with image', img, 'origin', oc)
asyncio.run(m())
"
```
Expected: `products 542`, `with image` ≈ 540, origin split across `中国 / 越南 / 美国` (+ maybe `None`).

- [ ] **Step 6: Run the server and hit it once with a real refresh**

```bash
cd backend && .venv/bin/uvicorn app.main:app --port 8000 &
sleep 2
curl -s -X POST localhost:8000/api/snapshots/import | python3 -m json.tool
curl -s localhost:8000/api/metrics/summary | python3 -m json.tool
curl -s "localhost:8000/api/products?search=48261" | python3 -m json.tool
kill %1
```
Expected: `import` returns `products_imported` ≈ 542, `products_created: 0`, `skus_not_found` small or empty; `summary` shows non-zero `total_value`; the product query shows a populated `latest_snapshot` with `us_landing_cost` set.

- [ ] **Step 7: Commit**

```bash
git add backend/app/seed.py backend/app/main.py backend/tests/test_metrics_router.py
git commit -m "feat: seed + FastAPI app + end-to-end metrics test; verified against live APIs"
```

---

## Chunk 2: Frontend

### Task 10: Copy the reference frontend and strip build artifacts

**Files:**
- Copy: `../low-turnover-tracker/frontend/` → `frontend/` (source only)

- [ ] **Step 1: Copy source, excluding generated dirs**

```bash
cd /Users/hyang/Documents/GitHub/PFA/low-turnover-tracker-pfa
rsync -a --exclude node_modules --exclude .svelte-kit --exclude build \
  ../low-turnover-tracker/frontend/ ./frontend/
cd frontend && npm install
```
Expected: install completes; `ls src/components` shows the 7 `.svelte` files.

- [ ] **Step 2: Confirm it builds as-is before edits**

```bash
cd frontend && npm run build
```
Expected: build succeeds (baseline before adaptation).

- [ ] **Step 3: Commit**

```bash
git add frontend
git commit -m "chore: import reference frontend as starting point"
```

---

### Task 11: `vite.config.ts`, `.env`, types, api client

**Files:**
- Modify: `frontend/vite.config.ts`
- Modify: `frontend/.env`, `frontend/.env.example`
- Modify: `frontend/src/lib/types.ts`
- Modify: `frontend/src/lib/api.ts`

- [ ] **Step 1: `vite.config.ts`** — change the production base path. Replace `'/perfume-sales-monitor'` with `'/low-turnover-tracker'` (adjust later if the deploy path differs):

```ts
paths: { base: command === 'build' ? '/low-turnover-tracker' : '' }
```

- [ ] **Step 2: `frontend/.env` / `.env.example`** — keep `VITE_API_BASE=http://127.0.0.1:8000` for local dev (unchanged from reference).

- [ ] **Step 3: `frontend/src/lib/types.ts`** — drop `is_brooklyn`, add `origin_country`; drop `brooklyn_skus` from `Summary`.

```ts
export interface Product {
	id: number;
	sku: string;
	origin_country: string | null;
	image_filename: string | null;
	latest_snapshot: Snapshot | null;
	previous_snapshot: Snapshot | null;
	baseline_snapshot: Snapshot | null;
}
```
```ts
export interface Summary {
	total_skus: number;
	total_us_stock: number;
	total_us_value: number;
	total_china_stock: number;
	total_china_value: number;
	total_stock: number;
	total_value: number;
	last_refreshed_at: string | null;
}
```
`Snapshot`, `SnapshotDate`, `TrendPoint`, `GoalProgress`, `ImportResult` stay as in the reference.

- [ ] **Step 4: `frontend/src/lib/api.ts`** — remove the `brooklyn_only` param and the `segment` args:

```ts
export function getProducts(params?: { search?: string; sort_by?: string }): Promise<Product[]> {
	const sp = new URLSearchParams();
	if (params?.search) sp.set('search', params.search);
	if (params?.sort_by) sp.set('sort_by', params.sort_by);
	const qs = sp.toString();
	return fetchJson(`/api/products${qs ? '?' + qs : ''}`);
}

export function getSummary(): Promise<Summary> { return fetchJson('/api/metrics/summary'); }
export function getTrends(): Promise<TrendPoint[]> { return fetchJson('/api/metrics/trends'); }
export function getGoalProgress(): Promise<GoalProgress> { return fetchJson('/api/metrics/goal-progress'); }
```
Keep `triggerWarehouseImport`, `getProduct`, `getProductHistory`, `getSnapshotDates`, `productImageUrl` unchanged.

- [ ] **Step 5: Typecheck**

```bash
cd frontend && npm run check
```
Expected: fails only in files not yet edited (Task 12/13). Note which — they're the next tasks.

- [ ] **Step 6: Commit**

```bash
git add frontend/vite.config.ts frontend/src/lib/types.ts frontend/src/lib/api.ts
git commit -m "feat(fe): drop segment/brooklyn from types + api, add origin_country"
```

---

### Task 12: i18n, layout, utils

**Files:**
- Modify: `frontend/src/lib/i18n.svelte.ts`
- Modify: `frontend/src/routes/+layout.svelte`
- Modify: `frontend/src/lib/utils.ts`

- [ ] **Step 1: `i18n.svelte.ts`** — retarget copy. In BOTH `en` and `zh` blocks:
  - `app_subtitle`: `en` → `'Low-Turnover Tracker'`; `zh` → `'低动销库存追踪'` (unchanged).
  - `dashboard_subtitle`: `en` → `'Year-end goal: reduce low-turnover stock value.'`; `zh` → `'年度目标：降低低动销库存价值。'`
  - Remove keys: `filter_brooklyn_only`, `skus_tracked`, `skus_total_incl_brooklyn`, `brooklyn_only_tag`.
  - Add keys: `col_origin` → `en` `'Origin'`, `zh` `'原产地'`; `skus_tracked_count` → `en` `'{n} SKUs tracked'`, `zh` `'追踪 {n} 个 SKU'`.
  - Keep everything else. `field_china_*` labels already read "Origin Stock / Origin FOB Cost" — leave them.

- [ ] **Step 2: `+layout.svelte`** — change the brand text. Replace the hard-coded `United Scents` in `.nav-brand` with `PFA`:

```svelte
<span class="nav-brand">
	PFA
	<span style="color:var(--color-accent);font-family:var(--font-body);font-weight:400;font-size:13px;letter-spacing:0.04em;margin-left:8px;opacity:0.75">{t('app_subtitle')}</span>
</span>
```

- [ ] **Step 3: `utils.ts`** — no code change needed (the `changeSinceBaseline` / `changeRatio` / formatters are segment-agnostic). Just update the stale comment mentioning "xlsx-imported baseline" to "first warehouse-API snapshot".

- [ ] **Step 4: Add `frontend/tests/utils.test.ts`** and wire Vitest.

Add to `frontend/package.json` devDependencies: `"vitest": "^2.1.0"`, and a script `"test": "vitest run"`. Then:

```ts
import { describe, expect, it } from 'vitest';
import { changeSinceBaseline, totalValue, formatCurrency, formatPct } from '../src/lib/utils';

const snap = (id: number, us: number, cn: number) => ({
	id, snapshot_date: '2026-08-01', source: 'warehouse_api',
	us_stock: null, us_landing_cost: null, us_stock_value: us,
	china_stock: null, china_fob_cost: null, china_stock_value: cn,
	ethel_current_stock: null, heller_current_stock: null, vernon_current_stock: null,
	ethel_expected_stock: null, heller_expected_stock: null, vernon_expected_stock: null,
	pending_transfer_stock: null, in_production_stock: null, api_last_updated: null,
});

describe('utils', () => {
	it('totalValue sums us + china values', () => {
		expect(totalValue({ latest_snapshot: snap(1, 100, 40) as any })).toBe(140);
	});
	it('changeSinceBaseline is a signed percentage vs baseline', () => {
		const p = { latest_snapshot: snap(2, 80, 0) as any, baseline_snapshot: snap(1, 100, 0) as any };
		expect(changeSinceBaseline(p)).toBeCloseTo(-20);
	});
	it('changeSinceBaseline is null when only one snapshot exists', () => {
		const p = { latest_snapshot: snap(1, 100, 0) as any, baseline_snapshot: snap(1, 100, 0) as any };
		expect(changeSinceBaseline(p)).toBeNull();
	});
	it('formatters', () => {
		expect(formatCurrency(1234.5)).toBe('$1,234.50');
		expect(formatPct(-12.34)).toBe('-12.3%');
	});
});
```

```bash
cd frontend && npm install && npm test
```
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/i18n.svelte.ts frontend/src/routes/+layout.svelte frontend/src/lib/utils.ts frontend/package.json frontend/package-lock.json frontend/tests/utils.test.ts
git commit -m "feat(fe): retarget i18n/brand copy, add utils vitest"
```

---

### Task 13: Dashboard, product table, products page, detail page

**Files:**
- Modify: `frontend/src/routes/+page.svelte`
- Modify: `frontend/src/components/SummaryCards.svelte`
- Modify: `frontend/src/components/ProgressGauge.svelte`
- Modify: `frontend/src/components/MoversSection.svelte` (no logic change; verify props)
- Modify: `frontend/src/routes/products/+page.svelte`
- Modify: `frontend/src/components/ProductTable.svelte`
- Modify: `frontend/src/routes/products/[sku]/+page.svelte`

- [ ] **Step 1: `+page.svelte`** — remove the segment state + toggle.
  - Delete `segment` state, `switchSegment`, `moversProducts` derived (use `allProducts` directly), and the `<div class="seg" role="radiogroup">…</div>` block.
  - `fetchData` becomes: `[summary, trends, progress, allProducts] = await Promise.all([getSummary(), getTrends(), getGoalProgress(), getProducts()]);`
  - `<SummaryCards {summary} />` (drop `{segment}`).
  - `<MoversSection products={allProducts} />`.

- [ ] **Step 2: `SummaryCards.svelte`** — drop the `segment` prop and the Brooklyn subtitle.

```svelte
<script lang="ts">
	import type { Summary } from '$lib/types';
	import { formatCurrency, formatNumber } from '$lib/utils';
	import { t } from '$lib/i18n.svelte';
	let { summary }: { summary: Summary } = $props();
</script>

<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:var(--space-3)">
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_skus')}</div>
		<div class="card-title">{formatNumber(summary.total_skus)}</div>
		<p class="card-body">{t('skus_tracked_count', { n: summary.total_skus })}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_stock_units')}</div>
		<div class="card-title">{formatNumber(summary.total_stock)}</div>
		<p class="card-body">{t('us_origin_line', { us: formatNumber(summary.total_us_stock), origin: formatNumber(summary.total_china_stock) })}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_stock_value')}</div>
		<div class="card-title">{formatCurrency(summary.total_value)}</div>
		<p class="card-body">{t('us_origin_line', { us: formatCurrency(summary.total_us_value), origin: formatCurrency(summary.total_china_value) })}</p>
	</div>
</div>
```

- [ ] **Step 3: `ProgressGauge.svelte`** — make it degrade gracefully when `target_value === 0` (placeholder). Add near the top of the markup, replacing the current single-return body with a guard:

```svelte
{#if progress.target_value <= 0}
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_value_reduction_goal')}</div>
		<p class="text-muted" style="margin:var(--space-2) 0 0">{t('goal_not_configured')}</p>
	</div>
{:else}
	<!-- existing gauge markup unchanged -->
{/if}
```
Add i18n key `goal_not_configured`: `en` `'Goal target not set yet.'`, `zh` `'尚未设置目标值。'`. Also change the hard-coded `new Date('2024-01-01')` start in `onTrack` to `new Date(progress.deadline)` minus one year is overkill — simplest correct fix: base "expected pace" on the first snapshot by passing `initial` date. If that's more than a 2-line change, leave `onTrack` as-is for v1 (it only tints a label).

- [ ] **Step 4: `products/+page.svelte`** — remove the Brooklyn filter.
  - Delete `brooklynOnly` state and the `<div class="seg">…</div>` radio block.
  - `filtered` derived keeps only the search filter.
  - Keep the search `<input>`.

- [ ] **Step 5: `ProductTable.svelte`** — swap the Brooklyn "Tag" column for an "Origin" column.
  - Header: replace `<th>{t('col_tag')}</th>` with `<th>{t('col_origin')}</th>`.
  - Body cell: replace the `{#if product.is_brooklyn}<span class="tag tag-accent">…</span>{/if}` block with `<td>{product.origin_country ?? '—'}</td>`.
  - Remove `col_tag` / `brooklyn_only_tag` usages.

- [ ] **Step 6: `products/[sku]/+page.svelte`** — remove the Brooklyn tag next to the title; optionally show origin.
  - Replace `{#if product.is_brooklyn}<span class="tag tag-accent">Brooklyn</span>{/if}` with `{#if product.origin_country}<span class="tag tag-neutral">{product.origin_country}</span>{/if}`.

- [ ] **Step 7: Typecheck + build**

```bash
cd frontend && npm run check && npm run build
```
Expected: 0 errors, build succeeds.

- [ ] **Step 8: Commit**

```bash
git add frontend/src
git commit -m "feat(fe): remove segmentation UI, add origin column, placeholder-safe goal gauge"
```

---

### Task 14: End-to-end verification in the browser

**Files:** none (verification only)

- [ ] **Step 1: Start backend (seeded + one refresh already done in Task 9) and frontend**

```bash
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000 &
cd frontend && npm run dev &
```

- [ ] **Step 2: Load `http://localhost:5173/`** and confirm:
  - SummaryCards show `Total SKUs` = 542 and non-zero stock value.
  - Stock Trend chart renders (single point is fine after one refresh).
  - Top/Slow Movers render "not enough history" until a 2nd refresh — acceptable.
  - The goal gauge shows "Goal target not set yet." (placeholder path).
  - No console errors; `/api/*` calls are 200.

- [ ] **Step 3: `http://localhost:5173/products`** — 542 rows, search narrows them, image thumbnails load, "Origin" column shows 中国/越南/美国, sort by each column works.

- [ ] **Step 4: Click a SKU** — detail page shows latest stock, US Landing Cost populated (from cost API), Origin FOB Cost, values, and the per-SKU history chart.

- [ ] **Step 5: Language toggle** — EN/中文 switch flips all visible copy.

- [ ] **Step 6: Second refresh, re-check trends**

```bash
curl -s -X POST localhost:8000/api/snapshots/import >/dev/null
```
Reload the dashboard — Movers now populate; trend chart has 2 points. (Two refreshes on the same calendar day update one snapshot, so to see 2 points you may need to wait for a date rollover or temporarily insert a back-dated snapshot for a manual check — note this, don't hack the DB in the plan.)

- [ ] **Step 7: Kill servers, commit any doc tweaks**

```bash
kill %1 %2 2>/dev/null
```

- [ ] **Step 8: Final commit**

```bash
git add -A
git commit -m "docs: verification notes for low-turnover-tracker-pfa"
```

---

## Verification Checklist

- [ ] `SELECT count(*) FROM product` = **542**
- [ ] `SELECT count(*) FROM product WHERE image_filename IS NOT NULL` ≈ **540**
- [ ] `origin_country` populated with 越南 / 中国 / 美国 (a few `NULL` acceptable if the source has blanks)
- [ ] `POST /api/snapshots/import` → `products_imported` ≈ 542, `products_created` = 0
- [ ] After import, `Product.us_landing_cost` set for the SKUs the cost API knows (= `msLandingCost`); `china_fob_cost` = `originFobCost`
- [ ] `/api/metrics/summary` `total_value` > 0 and matches Σ(snapshot `us_stock_value` + `china_stock_value`) for the latest date
- [ ] `/api/metrics/goal-progress` returns `target_value` from config, `value_reduction_pct` = 0 while target is 0
- [ ] Backend `pytest` — all green
- [ ] Frontend `npm run check` — 0 errors; `npm test` green; `npm run build` succeeds
- [ ] No `is_brooklyn` / `segment` / `SEGMENT_TARGETS` references remain (`grep -rn "brooklyn\|segment\|SEGMENT" backend/app frontend/src` returns nothing meaningful)
- [ ] Dashboard, products table (542), and a detail page all render with live data and images

## Notes / follow-ups (not v1 scope)

- Real `GOAL_TARGET_VALUE` + `GOAL_DEADLINE` to be supplied → set in `backend/.env`, gauge lights up automatically.
- Confirm the production deploy path and set `paths.base` in `vite.config.ts` + `CORS_ORIGINS` in `config.py` accordingly.
- If `POST` with 542 SKUs ever 4xx/timeouts, add fixed-size chunking (e.g. 200) in `warehouse_api._post` and merge the `data` lists.
- `mtLandingCost` is available from the cost API if a second US cost basis is ever needed.
- Consider a nightly cron hitting `POST /api/snapshots/import` on the deploy host (the in-process APScheduler job already covers this while the server runs).
```
