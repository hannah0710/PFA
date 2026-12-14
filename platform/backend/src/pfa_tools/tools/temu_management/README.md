# Temu 管理 (`tools/temu_management/`, pages `/temu_management`)

For the Temu SKUs and listings:

- how much e-commerce (retail) and wholesale stock each SKU has in NJ and CA,
  how fast it sells from each, and whether a region needs stock moved from
  wholesale, a transfer from the other region, or a purchase;
- each listing's size (L × W × H, inches), weight (lb + oz) and sales, and
  how many the current stock can make. A listing is **live when the sheet
  gives it a Temu SKU ID** (there is no live checkbox);
- how to pack several sets of one listing for one customer at the lowest
  billable weight (多套装箱估算);
- the Temu orders themselves.

## Where the data comes from

| What | Source | Login |
|---|---|---|
| SKUs, listings | Google Sheet "Temu选品" (Summary + Listing tabs), read as CSV export | none — the sheet is link-shared, read only |
| Stock | my168.com online stock (`OnlineStocks/OnlineStockPaged`) | attended my168 login |
| Sales | my168.com online orders (`OnlineOrders/OnlineOrderPaged` + `OnlineOrderGet`) | same |
| Size, weight, note | the sheet's **Listing Specs** tab (written by the tool through an Apps Script), mirrored locally | the script's secret |
| Pictures | the Product Info tab's SKU cells (each links to its res.pfa.com picture), read as a one-tab xlsx export since CSV drops links; else my168's stock `imagePath` | none |

The sheet link and the tabs' gids (Summary, Listing, and the picture tab) are in 设置.
Pictures are stored without a size; the pages ask res.pfa.com for `!200x200`
thumbnails and open `!800x800` on click. "只同步表格" reads the sheet
alone; "刷新全部数据" reads the sheet, then my168.

### Sheet (`sheet.py`, `catalog.py`)

- **Summary**: `ITEM NO.` = the SKU (wholesale number; my168's retail SKU is
  usually `<ITEM NO.>-A`).
- **Listing**: one row per listing. `ITEM NO.` is one SKU (`Pack` units) or
  several joined with `+`, each optionally `*n`; when those don't add up to
  `Pack` but `Pack` splits evenly over the parts (`W + R + L + K*2`, pack 8 →
  2 each), the even split is used, otherwise the listing is flagged.
- A sheet row is matched to a stored listing by Temu SKU ID, then name +
  ITEM NO., then `#` — so moving or inserting rows keeps what was entered for
  each listing. Listings deleted from the sheet are kept, marked "表格里已删".

### my168 (`integrations/my168/`, `source.py`)

Read from the site's own JS bundle (`https://www.my168.com/_nuxt/*.js`). Every
call is a multipart POST to `https://my168.com/<Controller>/<Action>`; list
calls take `filter` + `pageInfo` JSON strings and answer `{datas, pageInfo}`
(`pageInfo.amount` = rows). Headers: `ide` (token), `lang`, `service: YesShop`,
`area` (company), `hostname`, `offset_hours`. The login is attended like
biz.pfa.com's: a Chrome window opens at my168.com/login, the person signs in,
the token is read from the `ide` cookie and kept in memory only.

- Warehouses: `onlineWarehouseSelectAsEnumObjects` with `useWarehouseId=true`
  (without it the ids differ and every list comes back empty). This account
  sees **NJ(Heller)** and **CA**.
- Stock per warehouse: `quantityAvailable` (电商可用), `quantityWaitReceive`
  (待收货), `quantityOutbounding`, `quantityAbnormal`,
  `quantityWholesaleAvaialble` (sic, 批发可用), `quantityOrderLock` (批发锁定),
  `rate` (case pack). my168 has no wholesale in-transit figure.
- Orders: headers for the last `order_days` days, then each order's lines.
  A line's `shopProductNumber` is the **Temu SKU ID** (matches the sheet's
  Temu SKU ID column) and its `items` are the retail SKUs and pieces actually
  shipped (a mix set is split). An order already read and finished (shipped
  or cancelled) is not read again. Times are converted from +08:00 to local.

## Suggestions (`compute.py`)

Demand per SKU per region = pieces shipped from that region on Temu orders in
the last 7 or 30 days (设置), cancelled orders left out. A region is low when
retail available + wait-receive covers fewer than `low_days`; the gap up to
`target_days` is filled from that region's wholesale (→ retail), then the
other region's spare retail, then its wholesale (transfer), and the rest is a
purchase. Quantities round up to whole cases where stock allows. Only SKUs
used by a live listing (or by none) get suggestions.

Listing sales are matched by Temu SKU ID; listings without one in the sheet
show "—". Temu SKU IDs that had orders but no listing are listed on the stock
page so the sheet can be completed.

## Sizes and weights in the sheet (`specs.py`, `apps_script/Code.gs`)

So every copy of the tool shows the same numbers, sizes, weights and notes
live in two tabs the tool adds to the sheet (existing tabs are untouched):
**Listing Specs** (one row per listing, the source of truth) and **Listing
Spec Log** (one row per change, with who made it). The tool's own access to
the sheet is read only, so it writes through `apps_script/Code.gs`, deployed
on the sheet as a web app ("execute as me", "anyone") and guarded by a shared
secret; URL, secret and your name are in 设置 → 表格同步, where the steps and the
script are shown.

- An edit on the listings page is saved locally and written to the sheet at
  once; if that fails it is marked "待写入表格" and written on the next sync.
- Every sync writes pending edits, then reads Listing Specs back — the sheet
  wins, so numbers typed straight into the tab arrive too (logged as
  "来自表格"). A pending local edit is never overwritten by the read.
- Rows are keyed `temu:<Temu SKU ID>`, or `item:<ITEM NO.>|<name>` without
  one, falling back to `#` when a name changed.
- First setup: "把现有尺寸重量全部写入表格" writes every listing once.

## Multi-set packing (`packing.py`)

N sets of one listing are stacked as an nx × ny × nz block (all turned the
same way, any of six turns; the top layer may be part-full). Outer size =
block + the box allowance, each side rounded up to a whole inch; billable
weight = max(actual, L × W × H ÷ divisor) rounded up to a pound. The block
with the lowest billable weight wins (then smallest length + girth, then
fewest empty slots). When no single parcel fits the limits (longest side,
length + girth, weight), the sets are split evenly over the fewest parcels
that fit. The page also shows the billable weight of one waybill per set, for
comparison. Divisor (139 UPS / FedEx, 166 USPS), allowance, box weight and
limits are in 设置 → 装箱.

## Storage

`~/.pfa-tools/temu_management/temu.db` (SQLite): `products`, `listings` (with
the entered fields), `listing_edits` (every change), `syncs`, every my168
stock pull (`pulls` / `stock`), and every order read (`orders`, `order_lines`,
`order_items`). Version 1 databases (Excel import) are migrated on first use;
entered fields and their history carry over.
