"""Listings (from the Temu sheet, see ../store.py) ↔ my168 "My Products".

A listing with a Temu SKU ID needs a my168 shop product whose number is that
SKU ID and whose subs are the listing's retail SKUs (`<ITEM NO.>-A`) and
units. This finds the listings without one (or with a different one) and
creates the missing ones.
"""

import uuid
from typing import Callable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.integrations.my168.client import My168Client, My168Error

Progress = Callable[[str, int, int], None]

MISSING = "missing"
EXISTS = "exists"
DIFFERENT = "different"
PROBLEM = "problem"

RETAIL_SUFFIX = "-A"


def retail(item_no: str) -> str:
    item = item_no.strip()
    return item if item.upper().endswith(RETAIL_SUFFIX) else item + RETAIL_SUFFIX


def base_item(number: str) -> str:
    """A retail SKU back to its ITEM NO.: OS140-K-A → OS140-K."""
    n = number.strip()
    return n[: -len(RETAIL_SUFFIX)] if n.upper().endswith(RETAIL_SUFFIX) else n


def components(listing: dict) -> list[tuple[str, int]]:
    return [(str(c["sku"]), int(c["units"])) for c in listing.get("components") or []]


def entry(listing: dict) -> dict:
    return {
        "listing_id": listing.get("id"), "row": listing.get("listing_no"),
        "sku_id": str(listing.get("temu_sku_id") or "").strip(), "title": listing.get("name") or "",
        "item_no": listing.get("item_no") or "", "pack": listing.get("pack"), "type": listing.get("type") or "",
        "components": [{"item": i, "retail": retail(i), "quantity": q} for i, q in components(listing)],
        "problem": listing.get("warning") or ("" if components(listing) else tr("没有 ITEM NO.", "No ITEM NO.")),
    }


def product_subs(product: dict) -> list[tuple[str, int]]:
    return sorted((str(s.get("productNumber") or "").upper(), int(s.get("quantity") or 0))
                  for s in product.get("subs") or [])


def compare(listings: list[dict], products: list[dict]) -> list[dict]:
    """One entry per listing that has a Temu SKU ID (and is still in the sheet)."""
    by_number = {str(p.get("number") or "").strip(): p for p in products}
    out = []
    seen: set[str] = set()
    for l in listings:
        e = entry(l)
        if not e["sku_id"] or l.get("in_sheet") == 0:
            continue
        p = by_number.get(e["sku_id"])
        want = sorted((c["retail"].upper(), c["quantity"]) for c in e["components"])
        if e["sku_id"] in seen:
            e.update(status=PROBLEM, problem=tr("表里这个 SKU ID 出现了不止一次", "This SKU ID is listed more than once"))
        elif p is None:
            e["status"] = PROBLEM if e["problem"] else MISSING
        else:
            have = product_subs(p)
            e["my168"] = {"name": p.get("name"), "subs": [{"retail": n, "quantity": q} for n, q in have]}
            e["status"] = EXISTS if (e["problem"] or have == want) else DIFFERENT
        seen.add(e["sku_id"])
        out.append(e)
    return out


def product_name(comps: list[tuple[str, int]]) -> str:
    """The way the shop's products are named: OS140-K-3, (A+B+C)-2."""
    if len(comps) == 1:
        item, qty = comps[0]
        return f"{item}-{qty}"
    qtys = {q for _, q in comps}
    if len(qtys) == 1:
        return "(" + "+".join(i for i, _ in comps) + f")-{qtys.pop()}"
    return "(" + "+".join(f"{i}×{q}" for i, q in comps) + ")"


def build_command(sku_id: str, comps: list[tuple[str, int]], shop_id: str, catalog: dict[str, dict]) -> dict:
    """OnlineProductAdd's command, as the portal's "Add" page sends it.
    catalog: retail number (upper) → my168 product (ProductGetByNumber)."""
    subs = []
    for item, qty in comps:
        p = catalog[retail(item).upper()]
        subs.append({
            "id": str(uuid.uuid4()), "productImagePath": p.get("imagePath") or "", "productName": p.get("name") or "",
            "productNumber": p.get("number"), "replaceGroupMainProductNumber": "",
            "categoryName": p.get("categoryName") or "", "productId": p.get("id"), "quantity": qty, "bak": "",
        })
    return {
        "id": str(uuid.uuid4()), "name": product_name(comps), "number": sku_id, "bak": "", "subs": subs,
        "productShopMaps": [], "onlineShopId": shop_id,
        "lengthInch": 0, "widthInch": 0, "heightInch": 0, "weightOz": 0,
    }


def create(client: My168Client, entries: list[dict], shop_id: str, progress: Optional[Progress] = None) -> list[dict]:
    """Create each entry's product; one whose retail SKU my168 doesn't know
    (or that my168 refuses) is reported and skipped."""
    label = tr("在 my168 创建商品", "Creating products in my168")
    catalog: dict[str, Optional[dict]] = {}
    refused: dict[str, str] = {}  # retail SKU → my168's error for it
    results = []
    for n, e in enumerate(entries):
        if progress:
            progress(label, n, len(entries))
        comps = [(c["item"], c["quantity"]) for c in e["components"]]
        unknown = []
        for item, _ in comps:
            key = retail(item).upper()
            if key not in catalog:
                try:
                    catalog[key], refused[key] = client.product_by_number(retail(item)), ""
                except My168Error as exc:
                    if exc.is_auth_error:
                        raise
                    # my168 answers some unknown SKUs with an error (1001 "no
                    # such product under the current company"), not with null.
                    catalog[key], refused[key] = None, str(exc)
            if not catalog[key]:
                unknown.append(f"{retail(item)} ({refused[key]})" if refused[key] else retail(item))
        if unknown:
            results.append({"sku_id": e["sku_id"], "ok": False,
                            "message": tr(f"my168 找不到零售 SKU：{', '.join(unknown)}",
                                          f"my168 has no retail SKU: {', '.join(unknown)}")})
            continue
        try:
            command = build_command(e["sku_id"], comps, shop_id, {k: v for k, v in catalog.items() if v})
            client.add_online_product(command)
            results.append({"sku_id": e["sku_id"], "ok": True, "message": command["name"]})
        except Exception as exc:  # one refusal shouldn't stop the rest
            results.append({"sku_id": e["sku_id"], "ok": False, "message": str(exc)})
    if progress:
        progress(label, len(entries), len(entries))
    return results
