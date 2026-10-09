# PFA Tools

The team's internal tools on one site: one FastAPI backend (`backend/`, Python
package `pfa_tools`) and one SvelteKit frontend (`frontend/`). Tools so far:

- **仓库订单履约建议** (`tools/fulfillment/`, pages `/fulfillment`), described below;
- **补货建议** (`tools/restock/`, pages `/restock`), moved from
  `../restock-advisor` on 2026-10-08 with identical results. See
  [its README](backend/src/pfa_tools/tools/restock/README.md).

One login serves both tools.

Everything a tool shows is a suggestion, not an instruction.

## Run

```bash
./pfa web
```

The site and API run at http://127.0.0.1:8770. The first run (and any run after
a frontend change) builds the frontend first. If the server is already running,
`./pfa web` reuses it.

```bash
./pfa dev
```

Development mode: the frontend runs with hot reload on :5173 and proxies `/api`
to the backend, which reloads on code changes.

```bash
make test
```

Runs the backend pytest suite and the frontend type check.

Setup has already been done on this machine. Node 22 is in `~/.local/node` and
the `./pfa` script puts it on PATH; the backend venv is `backend/.venv`. To
recreate them, run `make install`. `./pfa` sets PYTHONPATH instead of relying
on an editable install: uv's `.pth` files come out hidden on this Mac, and
Python skips hidden `.pth` files (same as `../restock-advisor/restock`).

Data lives in `~/.pfa-tools/<tool>/`; set `PFA_DATA_DIR` to change it. The
biz.pfa.com token is never written anywhere. Login has an image code, so
"拉取最新数据" opens Chrome for a person to log in. The backend keeps the token
in memory until it stops or the token expires.

## Layout

```
backend/src/pfa_tools/
  core/                config (env), jobs (background pulls the pages poll)
  integrations/pfa/    shared biz.pfa.com access: auth (attended login), client
                       (headers, error envelope, paged reports with the server's
                       own default filter, a small thread pool), endpoints, ids
  tools/<tool>/        one folder per tool: its rules, api.py (router), sources
  api/main.py          mounts every tool's /api router and serves frontend/build
  cli.py               ./pfa <tool> <command> (fulfillment …, restock run …)
frontend/src/
  lib/api/             typed API calls per tool
  lib/<tool>/          page state shared by a tool's pages
  routes/<tool>/       the tool's pages
```

Tools depend on `core` and `integrations` only, never on each other.

**Adding a tool:**
1. Create `tools/<name>/` with an `api.py` (an `APIRouter` at `/api/<name>`).
2. Include the router in `api/main.py`.
3. Add CLI commands under a `typer.Typer` in `cli.py` if the tool needs them.
4. Add the pages under `frontend/src/routes/<name>/`.
5. Add a link in `routes/+layout.svelte` and a card on the home page.

## 仓库订单履约建议 (`tools/fulfillment/`)

Requirements: `仓库履约优先级工具-需求与方法说明.md` (2026-10-08). The tool
answers three questions for one warehouse (MT Vernon 2640 for now):

- which Confirmed orders can ship now;
- which can ship whole once containers are picked up;
- in what order to pick the containers up.

**Pull** (`sources/live.py`) works order first. Starting from stock reports
misses products whose stock sits in another company's warehouse.
1. OrderLockPaged for the warehouse, all products, status 16 → the order list.
2. OrderDetails for each order up to today + max(window, 30) days.
3. OrderLockPaged per product → each order line's on-hand and in-transit locks.
4. OrderExpectedSubPaged per short line → the shipments and containers it is
   locked on.
5. StockExpectedPaged per short product, expectedType 1 and −1 → what each
   container carries and how much of it is unlocked.

A pull is about 1,000 requests, 6 at a time. It is saved under
`~/.pfa-tools/fulfillment/runs/<warehouse>/<time>/` as `snapshot.json` plus the
raw responses in `raw.json`.

**Scope** (`scope.py`):
- Confirmed orders with Ship Date ≤ today + window (7 / 14 / 30 days, default
  30), overdue orders included.
- Excluded: DC Temu (by name and customer id) and MY TRADING INC.
- Inter-comp orders (customer MY SALES LLC) are left out unless switched on in
  设置.

**A / B / C** (`classify.py`):
- **A**: every line's on-hand lock (lock − in-transit lock) covers it.
- **B**: unlocked on-hand stock covers the rest once it is handed out. Free
  stock goes line by line: by ship date, and on the same day the bigger order
  (in pieces) first. B orders need locking first.
- **C**: still short; they wait for containers. A C order's lines also take
  free stock, and what remains is what a container must bring. This matches how
  the 10-08 run counted.
- When the order header's arrivalStatus disagrees with the line check, the order
  is listed under 缺口与异常.

**Arrived containers** (`arrived.py`):
- Without a pasted list, a container counts as arrived once its ETA has passed
  or falls within the next 7 days (设置 → 已到柜). The system's ETA often trails
  the real arrival: on 10-08, 11 containers already at port still showed ETAs
  from 10/09 to 10/24. An ETA more than 60 days back (设置) does not count:
  that is an abnormal record, such as DFSU6979899 with ETA 2025-05-06.
- A pasted list decides instead. Paste one container number or loading order
  per line, optionally with a date. Spellings like `2026United-155`,
  `United-155`, `2026年MT-171` and `26MT-171` all match.

**Matching** (`containers.py`):
- Containers are matched by loading order first, then by container number.
- A C line is covered when every container it is locked on has arrived and the
  locked quantity covers what it lacks.
- An order is ready when all its short lines are covered. Otherwise it is
  partial (some covered) or waiting.
- For uncovered lines, other arrived containers with enough unlocked stock of
  the product are listed as re-lock candidates. Check them in the system first.

**Pickup order** (`pickup.py`):
- **By Ship Date**: ready orders earliest first, each adding the containers it
  needs. On the same day, the container more of that day's orders need goes
  first, then the one more C orders need, then the one that arrived earlier.
- **By big-customer Cancel Date** (default): the soonest Burlington / Five
  Below cancel date on the container first, then the earliest ship date.
- An order is counted as ready to ship only once its last container is
  picked up.
- After the pickup list come the containers only partly-covered orders need,
  then the containers nothing depends on (shown greyed).

Exports (`export.py`):
- 仓库版: 现货可履约, 提柜顺序, 缺口与异常.
- 销售版: grouped by sales rep, order numbers only (SO# and Agent No.).

### Checked against 10-08

`tests/fulfillment/test_regression_1008.py` reads the 10-08 browser exports in
`~/Downloads`. They hold real order data, so they stay out of the repo, and the
test is skipped on machines without them.
- 271 orders → A 75 / B 20 / C 176 (Inter-comp included, as on 10-08).
- With the arrived list from the pickup sheet, 173 of 176 C orders are ready.
  The remaining three are 43868, 18921 and 18307.
- By Ship Date, the 27-container pickup order is identical to
  `MT_CA_提柜顺序_含取消日_20261008.xlsx`: same order, dependent counts,
  overdue counts, new and cumulative ready orders.
- By big-customer Cancel Date, every container falls in the same cancel-date
  group as in the manual "MT_CA Container Dealing Suggestion" sheet. Within a
  group the manual order was chosen by hand; the tool uses earliest ship date.

To load that day as a run:

```bash
./pfa fulfillment replay ~/Downloads/mt_ca_orderfirst_20261008.json ~/Downloads/mt_ca_c_eta2_20261008.json
```

### Not yet confirmed on a live pull

- The field names in steps 4–5 come from the portal's JS. Whether
  OrderExpectedSubSelectView / StockExpectedSelectView take `orderId` /
  `productId` as query parameters is a guess. `./pfa fulfillment probe` prints
  one response per endpoint to check.
- `transportStatusName` (In Transit / Receiveing / Arrived) as an arrival
  signal: compare it with a pasted list after a live pull.
- Other warehouses: `integrations/pfa/ids.py` lists only Vernon 2640. NJ
  warehouses are shared by several companies and need confirming first.
