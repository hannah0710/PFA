# PFA Tools

The team's internal tools on one site: one FastAPI backend (`backend/`, Python
package `pfa_tools`) and one SvelteKit frontend (`frontend/`). Tools so far:

- **仓库订单履约建议** (`tools/fulfillment/`, pages `/fulfillment`), described below;
- **补货建议** (`tools/restock/`, pages `/restock`), moved from
  `../restock-advisor` on 2026-10-08 with identical results. See
  [its README](backend/src/pfa_tools/tools/restock/README.md).
- **海运在途监控** (`tools/transit/`, pages `/transit`), described below.
- **PFA.com 订单看板** (`tools/pfacom/`, pages `/pfacom`), described below.
- **Temu 管理** (`tools/temu_management/`, pages `/temu_management`): SKUs and
  listings from the Temu Google Sheet, stock and Temu orders from my168.com,
  replenishment and transfer suggestions per NJ / CA, and the listings' size,
  weight and live status, kept in SQLite. See
  [its README](backend/src/pfa_tools/tools/temu_management/README.md).

One login serves every tool.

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
  cli.py               ./pfa <tool> <command> (fulfillment …, restock run …, transit …)
frontend/src/
  lib/api/             typed API calls per tool
  lib/<tool>/          page state shared by a tool's pages
  routes/<tool>/       the tool's pages
```

Tools depend on `core` and `integrations` only, never on each other.

**Language (中文 / EN):** the toggle in the top navigation picks the page
language, remembered per browser. Page text is written in place as a pair,
`t('补货建议', 'Restock')` (`frontend/src/lib/i18n.svelte.ts`). Every API call
carries the language (`X-Lang`, or `?lang=` on download links), and whatever
the backend words — labels, notes, warnings, settings help, job progress, Excel
exports — picks its text with `tr(zh, en)` (`core/i18n.py`). Settings fields
keep their English beside the Chinese (`label_en` / `help_en`, read through
`core.i18n.field`); warnings saved with a pull stay in Chinese and are shown in
English by matching their templates (`core.i18n.saved`). Data from biz.pfa.com
(product, customer, staff names, notes) is shown as is.

**Adding a tool:**
1. Create `tools/<name>/` with an `api.py` (an `APIRouter` at `/api/<name>`).
2. Include the router in `api/main.py`.
3. Add CLI commands under a `typer.Typer` in `cli.py` if the tool needs them.
4. Add the pages under `frontend/src/routes/<name>/`.
5. Add a link in `routes/+layout.svelte` and a card on the home page.
6. Word everything in both languages: `t(zh, en)` in the pages, `tr(zh, en)`
   in the backend; re-fetch on `onLang` in the tool's page state.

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

## 海运在途监控 (`tools/transit/`)

Which overseas containers are on their way, when each reaches which warehouse,
what's in it, whether a warehouse can unload what arrives each day, and what
looks wrong.

```
./pfa transit pull     log in, pull, save (~/.pfa-tools/transit/runs/<time>/)
./pfa transit show     the latest pull's summary
./pfa transit probe    one response per transport endpoint (field check)
```

**Pull** (`sources/live.py`):
1. `TransportOrderPaged`, the transport-order list (biz.pfa.com/transport-order/manage),
   type Overseas, status In Loading / In Transit / Receiving. The query must
   use Pfa Technology LLC as `corpId`. The login's default corp (MY SALES)
   returns no overseas orders.
   One row per container: number, loading order (`orderNumber`, 2026MT-208),
   forwarder note (`bak`), ETA (`deliveryDate`), destination warehouse
   (`toWarehouseName`), and receiving start (`arrivedDate`).
2. `TransportOrderSubSelect` per container in scope: its SKUs, and the pieces
   customer orders have locked on it (`quantityLock`).
3. Customer orders waiting on these containers, when "拉数时检查锁柜订单" is
   on. This step runs only for locked SKUs on containers still at sea:
   `OrderLockPaged` per (warehouse, product) gives the orders and their ship
   dates. `OrderExpectedSubPaged` runs only for orders whose ship date is
   earlier than the container's arrival + window, and says which container
   the lock is on. `OrderDetails` then gives the cancel dates. Neither
   OrderExpectedSubPaged nor StockExpectedPaged lists in bulk: with a blank
   order or product they return nothing.

4. Target-warehouse changes. `OperationInfoSelect` (the "Trace" popup, POST
   `id` + `sourceType` 9) gives each transport order's log. A warehouse change
   reads "Transportation Target Warehouse Change" (运输目标仓库变更). The log
   is checked for every container in scope, plus the ones seen in scope within
   `move_days` that have left the on-the-way list since. A container can be
   moved and received before the next pull, like OOLU9967262 on 10-15. Those
   are looked up again by their transport-order number. For each change, the
   orders locked on that container are looked up at the old and the new
   warehouse.

**Moves** (`moves.py`, `history.py`). The log says *when* the target warehouse
changed and *who* changed it, but not from what to what. The pulls tell
instead. `warehouse_history.json` keeps each container's warehouse per pull
(and in which run), built from the saved runs the first time.
- The warehouse at the last pull before the change is the old one; the one at
  the first pull after is the new one.
- A change made before the first pull that saw the container has an unknown
  old warehouse.
- A first assignment (from no warehouse) is not a move. Neither is a change
  that ends where it started.
- Orders shown for a move:
  - those locked on the container now;
  - those locked on it at the last pull before the change that aren't locked
    on it any more (the lock was released or moved).

**Scope.** The warehouses in settings (default: Vernon 2640, Ethel, Heller,
Onderdonk) plus any container with no warehouse yet that sails to one of
their ports. Containers for agents, transfers and other countries are left out.

**Unloading pressure** (`unload.py`). A container reaches the warehouse on
ETA + offset. A container that is late counts as arriving today. Each day a
warehouse unloads up to its capacity for that weekday (settings, per warehouse).
Containers that don't fit wait until the next day. A day is yellow when some
wait, and red when more than an average day's work is waiting. A record late
beyond "陈旧" days is left out. Receiving containers don't queue.

**Exceptions** (`exceptions.py`). Four groups:
- **ETA passed but not arrived.**
- **Stuck or doubtful.** This covers:
  - receiving for too long, counted from `arrivedDate`;
  - stale records;
  - the portal's 收货异常 flag;
  - no container number;
  - no warehouse.
- **Order impact.** An order line waits on a container that reaches the
  warehouse after its ship or cancel date, or within the window before the
  ship date. Orders of the customers in "订单检查排除客户" (default DC Temu,
  MY TRADING INC, same as fulfillment) are skipped; one issue per order per
  container.
- **Target warehouse changed.** A move within `move_days`. It is high when
  orders of the old warehouse were locked on the container.

On 10-15 the transport list held 425 overseas orders. 230 were in scope;
78 of them were stale (ETA more than 30 days ago, still not received), some
from 2021–2025. These old records are why "陈旧" is a separate setting.

## PFA.com 订单看板 (`tools/pfacom/`)

PFA.com's sales orders during the trial run: how many come in each day, who
placed them, how many complete, whether customers come back, and how fast
orders ship.

```
./pfa pfacom pull     log in, pull, save (~/.pfa-tools/pfacom/runs/<time>/)
./pfa pfacom show     the latest pull's summary, launch date to today
```

**Pull** (`sources/live.py`). About 1,300 requests on the first pull, under a
minute; later pulls reuse the logs of orders that were already closed.
1. `OrderPaged` with `corpId` PFA.com, every status, since 2024: one row per
   order. Orders from before the launch are pulled too, so a customer's first
   order is known.
2. `OperationInfoSelect` (sourceType 1) per order: the change log. It shows who
   created the order, audits, cancels (operator "Auto Created" is the system)
   and completion.
3. `InvoiceReceiveCollectionPagedForSales`: payments and refunds, matched to
   orders by number. This list only answers under the PFA.com company, so the
   pull switches the login there (`/Home/ChangeLoginCorp`) as its last step
   and switches back. The switch retires the old token, and the new one is
   kept. It also changes the company shown in the person's own Chrome while
   the pull runs. Orders and the WMS are read before this switch.
   - Since 2026-11-10 a login on PFA.com lists no companies and every switch
     out is refused. A new sign-in starts back on the person's own company,
     so after a refused switch the token is dropped and the next pull signs
     in again.
   - Stripe payments carry the US wall clock at UTC−7 labelled +08:00.
     Read that way, 11526 is paid 23 s after checkout.
   - Check and wire payments carry only a date (midnight Pacific).
   - Home/Index's company list leaves out the company the login is on, so
     the company to switch back to (MY SALES, MY TRADING) is looked up by
     name. If there is no way back, the pull doesn't switch at all.
4. wms.pfa.com, read before the switch to PFA.com (it answers 1005 there),
   with the same token and the header `service: WMS`: the wholesale outbound orders (`SOOrderPaged`) of the
   warehouses PFA.com orders ship from. These are MY SALES' Ethel and Heller,
   and MY TRADING's Vernon 2640, read by putting `corpId` in the filter.
   - The rows are matched by the fulfilling company's order number
     (`externalNumber` "@93482").
   - Each row's `SOOrderDetails` gives every line's allocate, pick and ship
     time. The order-level `deliveryTime` is rewritten whenever the biz
     order is edited later; the lines' `shippedTime` isn't.
   - Details are read only for shipped rows, at most 40 new ones a pull,
     newest first, and kept from then on. After about 210 WMS detail
     requests in a couple of minutes, every pfa.com host refused this
     machine's connections for about four minutes. So the history fills in
     over a few pulls; until then those orders have no stages.
   - A warehouse that can't be read keeps the rows of the last pull that
     read it, with a warning, so stages and details aren't lost. Its
     warehouse progress may then be out of date. With nothing to keep, ship
     time falls back to the portal's completion time.

**Channel** (`compute.py`), one per order:
- **销售报价单下单**: the order links a CQ sales quotation.
- **客户自助下单**: PFA Order = yes, created by the customer's own account.
- **销售直接录入**: everything else. These are staff orders without a
  quotation (the Yiwu social-media team, for example), and pfa.com orders
  that a staff account placed for a customer.

Staff accounts are the creators of orders not placed at checkout, plus
everyone who audited an order.

**Outcome.** Completed, cancelled or open. A cancel is one of three kinds:
- 超时未付款: status Cancelled (Unpaid Timeout), or cancelled by the system;
- 客户自己取消: cancelled by the account that placed the order;
- 内部取消: cancelled by staff.

Completion rate = completed ÷ (completed + cancelled). Open orders are left out.

**Ship time** = shipped − ready.
- *Shipped* is the WMS time of the outbound order's last line, or else the
  portal's completion. Both are the same moment: the system completes the
  order when the WMS ships it.
- *Ready*: a Prepaid order is ready once paid. If the payment was entered
  after the order shipped, it is ready from the audit instead. Any other
  order is ready once audited.

With the WMS times, ship time splits into four back-to-back stages, whose
means add up to the mean ship time:
- 下发仓库: ready → the WMS gets the outbound order;
- 等待分配: → allocation starts;
- 分配拣货: → the last line is picked;
- 拣货到出库: → the last line ships.

**Customers.** Lifetime numbers use every PFA.com order. New vs returning
goes by the date of the first order.
- *N-day repurchase*: customers whose first completed order is in the range
  and at least N days old, and who completed another order within N days.
- *From sales to self-service*: customers whose first order was entered by
  sales and who later ordered on the site themselves.

**Left out:** customers whose name contains a test keyword (`test`), and the
excluded customers (default `PFA Technology LLC`, the company's own orders).
Both are set in 设置.

**What needs someone now** covers orders created since the launch date only:
- *待发货积压*: ready more than N days and not completed, with where each
  one is in the WMS (not released yet, Wait Allocate, Allocated, Picked …);
- *待付款*: Prepaid and unpaid.

Older orders that never closed are only counted.
