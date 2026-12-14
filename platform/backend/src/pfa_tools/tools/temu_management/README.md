# Temu 管理 (`tools/temu_management/`, pages `/temu_management`)

Two questions for the Temu SKUs:

- how much stock each SKU has in each warehouse — NJ (Ethel, Heller) and CA,
  retail and wholesale, on hand and incoming — and whether a region needs
  replenishing, a transfer, or a purchase;
- for each Temu listing: its size (L × W × H, inches), weight (lb + oz),
  whether it is live, and how many the current stock can make.

## Catalog

Import `Temu选品.xlsx` on 设置与导入 (or `./pfa temu import FILE.xlsx`):

- **Summary** → the SKUs. `ITEM NO.` is the wholesale number; the report's
  retail SKU is usually `<ITEM NO.>-A`.
- **Listing** → one listing per row, keyed by `#`. `ITEM NO.` is one SKU
  (`Pack` units of it) or several joined with `+`, each optionally `*n`. When
  the parts don't add up to `Pack` but `Pack` splits evenly over them
  (`W + R + L + K*2`, pack 8 → 2 each) the even split is used; otherwise the
  listing is flagged.

Re-importing updates what the workbook says. What people entered on the
listings page (size, weight, live, note) is never overwritten.

## Stock

拉取最新库存 logs in the shared way (a Chrome window, the person types the
code; the token stays in memory) and reads
https://biz.pfa.com/online-statistics/sales-restock-analysis — the same
endpoints as the restock tool (`OnlineSalesRestockAnalysisManage` / `…Paged`,
see `tools/restock/README.md`). The page's default filter, with
`existingSales: false` (most Temu SKUs have no sales yet) and `number` set to
one SKU per request. If more than half the SKUs come back empty, the whole
report is read once and matched locally instead.

Per warehouse (`sums`), in pieces:

| Column | Field |
|---|---|
| Retail on hand | `quantityAvailable` |
| Retail incoming | `quantityBookingWaitReceive` + `quantityTransferWaitReceive` |
| Wholesale on hand | `quantityWholesaleAvaialble` |
| Wholesale incoming | `quantityWholesaleExpected` |
| Wholesale locked | own + transfer order locks, pending approval included |

Two retail SKUs of one wholesale product add their retail stock; the wholesale
stock they both report is counted once.

## Suggestions (`compute.py`)

Daily demand = the report's 7- or 30-day average, split NJ / CA by 设置's NJ
share. A region is low when retail on hand + incoming covers fewer than
`low_days`; the gap up to `target_days` is filled, in order, from that
region's wholesale stock (→ retail), the other region's spare retail then
wholesale (transfer), wholesale incoming (wait), and the rest is a purchase.
Quantities round up to whole cases where stock allows. Only SKUs used by a
live listing (or by no listing) get suggestions.

## Storage

`~/.pfa-tools/temu_management/temu.db` (SQLite):
`products`, `listings` (with the entered fields), `listing_edits` (every
change: field, old, new, when), and every pull in `pulls` / `stock` / `sales`
— kept, so earlier stock can be read back (`/api/temu_management/skus/<sku>/history`).
