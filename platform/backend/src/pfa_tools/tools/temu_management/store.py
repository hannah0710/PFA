"""The tool's data store: one SQLite file, ~/.pfa-tools/temu_management/temu.db.

Catalog (from the Google Sheet, see sheet.py):
- `products`: the SKUs. `in_sheet` = 0 once a sync no longer finds one.
- `listings`: one row per listing, with what people enter on the listings page
  (size, weight, note). A listing is live when it has a Temu SKU ID in the
  sheet (the old `alive` column is no longer used). A sheet row is matched to a stored listing by
  Temu SKU ID, then by name + ITEM NO., then by `#` — so reordering or
  inserting rows in the sheet keeps each listing's entries with it. Listings
  gone from the sheet stay, with `in_sheet` = 0.
- `listing_edits`: every change made on the listings page.
- `syncs`: each sheet read.

my168 (see source.py):
- `pulls` + `stock`: each stock pull, every retail SKU my168 lists, kept.
- `orders`, `order_lines`, `order_items`: Temu orders, kept and updated in
  place — the sales history the suggestions are computed from.
"""

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

from pfa_tools.core.config import tool_dir
from pfa_tools.tools.temu_management.catalog import Workbook

TOOL = "temu_management"
VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    batch INTEGER,
    pack TEXT NOT NULL DEFAULT '',
    in_sheet INTEGER NOT NULL DEFAULT 1,
    image_url TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_no INTEGER,
    temu_sku_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    item_no TEXT NOT NULL DEFAULT '',
    batch INTEGER,
    brand TEXT NOT NULL DEFAULT '',
    pack INTEGER,
    type TEXT NOT NULL DEFAULT '',
    components TEXT NOT NULL DEFAULT '[]',
    warning TEXT NOT NULL DEFAULT '',
    in_sheet INTEGER NOT NULL DEFAULT 1,
    length_in REAL,
    width_in REAL,
    height_in REAL,
    weight_lb REAL,
    weight_oz REAL,
    alive INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL,
    updated_at TEXT,
    spec_dirty INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS listing_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    field TEXT NOT NULL,
    old TEXT,
    new TEXT,
    source TEXT NOT NULL DEFAULT 'page'
);
CREATE INDEX IF NOT EXISTS listing_edits_listing ON listing_edits (listing_id, at);
CREATE TABLE IF NOT EXISTS syncs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    products INTEGER NOT NULL,
    listings INTEGER NOT NULL,
    added INTEGER NOT NULL,
    removed INTEGER NOT NULL,
    warnings TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS pulls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pulled_at TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    stock_rows INTEGER NOT NULL DEFAULT 0,
    orders INTEGER NOT NULL DEFAULT 0,
    warnings TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS stock (
    pull_id INTEGER NOT NULL REFERENCES pulls(id),
    retail_sku TEXT NOT NULL,
    warehouse TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    retail_available REAL NOT NULL DEFAULT 0,
    wait_receive REAL NOT NULL DEFAULT 0,
    outbounding REAL NOT NULL DEFAULT 0,
    abnormal REAL NOT NULL DEFAULT 0,
    wholesale_available REAL NOT NULL DEFAULT 0,
    wholesale_locked REAL NOT NULL DEFAULT 0,
    case_rate INTEGER,
    image_path TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (pull_id, retail_sku, warehouse)
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    number TEXT NOT NULL,
    shop TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '',
    warehouse TEXT NOT NULL DEFAULT '',
    status INTEGER,
    status_name TEXT NOT NULL DEFAULT '',
    created_at TEXT,
    confirmed_at TEXT,
    delivered_at TEXT,
    detail_read INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_created ON orders (created_at);
CREATE TABLE IF NOT EXISTS order_lines (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(id),
    shop_sku TEXT NOT NULL DEFAULT '',
    shop_name TEXT NOT NULL DEFAULT '',
    product_number TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS order_lines_order ON order_lines (order_id);
CREATE TABLE IF NOT EXISTS order_items (
    id TEXT PRIMARY KEY,
    line_id TEXT NOT NULL REFERENCES order_lines(id),
    product_number TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS order_items_line ON order_items (line_id);
"""

#: Fields the listings page may change, and their types.
EDITABLE = {
    "length_in": float, "width_in": float, "height_in": float,
    "weight_lb": float, "weight_oz": float, "note": str,
}

STOCK_FIELDS = (
    "retail_available", "wait_receive", "outbounding", "abnormal", "wholesale_available", "wholesale_locked",
)

_lock = threading.Lock()


def path() -> Path:
    return tool_dir(TOOL) / "temu.db"


def _migrate(db: sqlite3.Connection) -> None:
    """Version 1 (Excel import, biz.pfa.com stock) → 2. Listings keep their
    entries (id = the old `#`, so their edit log still points at them); the
    old stock pulls came from another report and are dropped."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    version = 0
    if "meta" in tables:
        row = db.execute("SELECT value FROM meta WHERE key='version'").fetchone()
        version = int(row[0]) if row else 0
    if version >= VERSION:
        return
    if "listings" in tables and "imported_at" in {r[1] for r in db.execute("PRAGMA table_info(listings)")}:
        db.execute("ALTER TABLE listings RENAME TO listings_v1")
        if "listing_edits" in tables:
            db.execute("ALTER TABLE listing_edits RENAME TO listing_edits_v1")
        if "products" in tables:
            db.execute("ALTER TABLE products RENAME TO products_v1")
        for t in ("stock", "sales", "pulls"):
            if t in tables:
                db.execute(f"DROP TABLE {t}")
        db.executescript(SCHEMA)
        db.execute(
            """INSERT INTO listings (id, listing_no, temu_sku_id, name, item_no, batch, brand, pack, type, components,
                                     warning, length_in, width_in, height_in, weight_lb, weight_oz, alive, note,
                                     synced_at, updated_at)
               SELECT listing_no, listing_no, temu_sku_id, name, item_no, batch, brand, pack, type, components, warning,
                      length_in, width_in, height_in, weight_lb, weight_oz, alive, note, imported_at, updated_at
               FROM listings_v1""")
        db.execute("""INSERT INTO listing_edits (listing_id, at, field, old, new)
                      SELECT listing_no, at, field, old, new FROM listing_edits_v1 ORDER BY id""")
        db.execute("""INSERT INTO products (sku, name, brand, batch, pack, synced_at)
                      SELECT sku, name, brand, batch, pack, imported_at FROM products_v1""")
        for t in ("listings_v1", "listing_edits_v1", "products_v1"):
            db.execute(f"DROP TABLE {t}")
    db.executescript(SCHEMA)
    # Columns added after version 2 shipped.
    for table, column, kind in (("products", "image_url", "TEXT NOT NULL DEFAULT ''"),
                                ("stock", "image_path", "TEXT NOT NULL DEFAULT ''"),
                                ("listings", "spec_dirty", "INTEGER NOT NULL DEFAULT 0"),
                                ("listing_edits", "source", "TEXT NOT NULL DEFAULT 'page'")):
        if column not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('version', ?)", (str(VERSION),))


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One connection per call, a transaction around it; writes are serialized."""
    with _lock:
        conn = sqlite3.connect(path())
        conn.row_factory = sqlite3.Row
        try:
            _migrate(conn)
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# --- catalog ------------------------------------------------------------------------


def _match(existing: list[dict], used: set[int], l) -> Optional[int]:
    """The stored listing a sheet row is: same Temu SKU ID, else same name and
    ITEM NO., else same `#` with the same name or no name stored."""
    def free(rows):
        return next((r["id"] for r in rows if r["id"] not in used), None)

    if l.temu_sku_id:
        hit = free([r for r in existing if r["temu_sku_id"] == l.temu_sku_id])
        if hit:
            return hit
    hit = free([r for r in existing if r["name"] == l.name and r["item_no"] == l.item_no])
    if hit:
        return hit
    return free([r for r in existing if r["listing_no"] == l.listing_no and not r["temu_sku_id"]
                 and (r["item_no"] == l.item_no)])


def sync_catalog(wb: Workbook, warnings: Optional[list[str]] = None) -> dict:
    """Make the stored catalog what the sheet says. People's entries stay."""
    at = now()
    with connect() as db:
        db.execute("UPDATE products SET in_sheet = 0")
        for p in wb.products:
            image = wb.images.get(p.sku, "")
            db.execute(
                """INSERT INTO products (sku, name, brand, batch, pack, in_sheet, image_url, synced_at)
                   VALUES (?,?,?,?,?,1,?,?)
                   ON CONFLICT(sku) DO UPDATE SET name = excluded.name, brand = excluded.brand,
                     batch = excluded.batch, pack = excluded.pack, in_sheet = 1,
                     image_url = CASE WHEN excluded.image_url != '' THEN excluded.image_url ELSE products.image_url END,
                     synced_at = excluded.synced_at""",
                (p.sku, p.name, p.brand, p.batch, p.pack, image, at),
            )
        existing = [dict(r) for r in db.execute("SELECT id, listing_no, temu_sku_id, name, item_no, in_sheet FROM listings")]
        was_in = {r["id"] for r in existing if r["in_sheet"]}
        used: set[int] = set()
        added = 0
        for l in wb.listings:
            comps = json.dumps([{"sku": c.sku, "units": c.units} for c in l.components])
            values = (l.listing_no, l.temu_sku_id, l.name, l.item_no, l.batch, l.brand, l.pack, l.type, comps, l.warning, at)
            hit = _match(existing, used, l)
            if hit is None:
                cur = db.execute(
                    """INSERT INTO listings (listing_no, temu_sku_id, name, item_no, batch, brand, pack, type,
                                             components, warning, synced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""", values)
                used.add(int(cur.lastrowid))
                added += 1
            else:
                used.add(hit)
                db.execute(
                    """UPDATE listings SET listing_no=?, temu_sku_id=?, name=?, item_no=?, batch=?, brand=?, pack=?,
                         type=?, components=?, warning=?, synced_at=?, in_sheet=1 WHERE id=?""", (*values, hit))
        gone = [i for i in (r["id"] for r in existing) if i not in used]
        if gone:
            db.execute(f"UPDATE listings SET in_sheet = 0 WHERE id IN ({','.join('?' * len(gone))})", gone)
        removed = len([i for i in gone if i in was_in])
        warn = (warnings or []) + [f"#{l.listing_no} {l.name}: {l.warning}" for l in wb.listings if l.warning]
        db.execute("INSERT INTO syncs (at, products, listings, added, removed, warnings) VALUES (?,?,?,?,?,?)",
                   (at, len(wb.products), len(wb.listings), added, removed, json.dumps(warn, ensure_ascii=False)))
    return {"at": at, "products": len(wb.products), "listings": len(wb.listings), "added": added,
            "removed": removed, "warnings": warn}


def last_sync() -> Optional[dict]:
    with connect() as db:
        row = db.execute("SELECT * FROM syncs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    out = dict(row)
    out["warnings"] = json.loads(out["warnings"] or "[]")
    return out


def products(include_removed: bool = False) -> list[dict]:
    with connect() as db:
        where = "" if include_removed else "WHERE in_sheet = 1"
        return [dict(r) for r in db.execute(f"SELECT * FROM products {where} ORDER BY COALESCE(batch, 99), rowid")]


def listings(include_removed: bool = True) -> list[dict]:
    with connect() as db:
        where = "" if include_removed else "WHERE in_sheet = 1"
        rows = [dict(r) for r in db.execute(
            f"SELECT * FROM listings {where} ORDER BY in_sheet DESC, listing_no, id")]
    for r in rows:
        r["components"] = json.loads(r["components"] or "[]")
        r["spec_dirty"] = bool(r["spec_dirty"])
        # A listing is live when the sheet gives it a Temu SKU ID.
        r["alive"] = bool(r["temu_sku_id"])
        r["in_sheet"] = bool(r["in_sheet"])
    return rows


def listing(listing_id: int) -> Optional[dict]:
    return next((l for l in listings() if l["id"] == listing_id), None)


def _coerce(field: str, value):
    kind = EDITABLE[field]
    if value is None or value == "":
        return "" if kind is str else None
    if kind is bool:
        return 1 if value in (True, 1, "1", "true", "True") else 0
    if kind is float:
        number = float(value)
        if number < 0:
            raise ValueError(f"{field} cannot be negative")
        return number
    return str(value).strip()


def update_listing(listing_id: int, changes: dict) -> dict:
    """Apply the page's edits; each changed field is logged in listing_edits."""
    return edit_listing(listing_id, changes)[0]


def edit_listing(listing_id: int, changes: dict, source: str = "page") -> tuple[dict, list[tuple]]:
    """(the listing, [(field, old, new)]). An edit made here (source "page")
    marks the listing unsynced until it reaches the sheet; one read from the
    sheet ("sheet") doesn't."""
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise ValueError(f"cannot edit: {', '.join(sorted(unknown))}")
    values = {k: _coerce(k, v) for k, v in changes.items()}
    at = now()
    with connect() as db:
        row = db.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
        if row is None:
            raise KeyError(listing_id)
        changed = {k: v for k, v in values.items() if row[k] != v}
        for k, v in changed.items():
            db.execute(
                "INSERT INTO listing_edits (listing_id, at, field, old, new, source) VALUES (?,?,?,?,?,?)",
                (listing_id, at, k, None if row[k] is None else str(row[k]), None if v is None else str(v), source),
            )
        if changed:
            sets = ", ".join(f"{k} = ?" for k in changed)
            dirty = ", spec_dirty = 1" if source == "page" else ""
            db.execute(f"UPDATE listings SET {sets}, updated_at = ?{dirty} WHERE id = ?",
                       (*changed.values(), at, listing_id))
        diffs = [(k, row[k], v) for k, v in changed.items()]
    return listing(listing_id), diffs  # type: ignore[return-value]


def mark_synced(ids: list[int]) -> None:
    if not ids:
        return
    with connect() as db:
        db.execute(f"UPDATE listings SET spec_dirty = 0 WHERE id IN ({','.join('?' * len(ids))})", ids)


def apply_specs(rows: list[dict]) -> dict:
    """Make listings match the sheet's Listing Specs rows (sheet wins), except
    listings with an edit not yet written to the sheet.

    One row counts per listing. Giving a listing a (new) Temu SKU ID changes
    its key, and the next edit adds a row under the new key while the old one
    stays in the tab: the row with the current key wins, else the last one."""
    from pfa_tools.tools.temu_management import specs

    current = [l for l in listings() if l["in_sheet"]]
    by_key = {specs.key(l): l for l in current}
    by_no = {l["listing_no"]: l for l in current}
    updated, unmatched = 0, 0
    exact: dict[int, dict] = {}
    fallback: dict[int, dict] = {}
    for r in rows:
        l = by_key.get(str(r.get("Key") or ""))
        if l is not None:
            exact[l["id"]] = r
        else:
            try:
                no = int(float(r.get("#")))
            except (TypeError, ValueError):
                no = None
            l = by_no.get(no)
            if l is not None and str(r.get("Listing") or "") not in ("", l["name"]):
                l = None
            if l is None:
                unmatched += 1
            else:
                fallback[l["id"]] = r
    for l in current:
        r = exact.get(l["id"]) or fallback.get(l["id"])
        if r is None or l["spec_dirty"]:
            continue
        want = {k: v for k, v in specs.values(r).items() if l[k] != v}
        if want:
            edit_listing(l["id"], want, source="sheet")
            updated += 1
    return {"rows": len(rows), "updated": updated, "unmatched": unmatched}


def edits(listing_id: Optional[int] = None, limit: int = 500) -> list[dict]:
    with connect() as db:
        if listing_id is None:
            rows = db.execute("SELECT * FROM listing_edits ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = db.execute("SELECT * FROM listing_edits WHERE listing_id = ? ORDER BY id DESC LIMIT ?",
                              (listing_id, limit))
        return [dict(r) for r in rows]


# --- my168 stock pulls ------------------------------------------------------------------


def save_pull(stock_rows: list[dict], requests: int, orders: int, warnings: list[str]) -> int:
    with connect() as db:
        cur = db.execute("INSERT INTO pulls (pulled_at, requests, stock_rows, orders, warnings) VALUES (?,?,?,?,?)",
                         (now(), requests, len(stock_rows), orders, json.dumps(warnings, ensure_ascii=False)))
        pull_id = int(cur.lastrowid)
        cols = ("retail_sku", "warehouse", "name", *STOCK_FIELDS, "case_rate", "image_path")
        db.executemany(
            f"INSERT OR REPLACE INTO stock (pull_id, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
            [(pull_id, *(r.get(c) for c in cols)) for r in stock_rows],
        )
    return pull_id


def pulls(limit: int = 60) -> list[dict]:
    with connect() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM pulls ORDER BY id DESC LIMIT ?", (limit,))]
    for r in rows:
        r["warnings"] = json.loads(r["warnings"] or "[]")
    return rows


def pull(pull_id: Optional[int] = None) -> Optional[dict]:
    with connect() as db:
        if pull_id is None:
            head = db.execute("SELECT * FROM pulls ORDER BY id DESC LIMIT 1").fetchone()
        else:
            head = db.execute("SELECT * FROM pulls WHERE id = ?", (pull_id,)).fetchone()
        if head is None:
            return None
        out = dict(head)
        out["warnings"] = json.loads(out["warnings"] or "[]")
        out["stock"] = [dict(r) for r in db.execute("SELECT * FROM stock WHERE pull_id = ?", (head["id"],))]
    return out


# --- my168 orders ------------------------------------------------------------------------


def orders_needing_detail(ids: list[str]) -> set[str]:
    """Of these orders, the ones whose lines haven't been read yet."""
    if not ids:
        return set()
    with connect() as db:
        done = {r[0] for r in db.execute(
            f"SELECT id FROM orders WHERE detail_read = 1 AND id IN ({','.join('?' * len(ids))})", ids)}
    return set(ids) - done


def save_orders(headers: list[dict], details: dict[str, dict]) -> None:
    """Upsert order headers; replace the lines of every order in `details`."""
    at = now()
    with connect() as db:
        for o in headers:
            db.execute(
                """INSERT INTO orders (id, number, shop, platform, warehouse, status, status_name, created_at,
                                       confirmed_at, delivered_at, detail_read, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,0,?)
                   ON CONFLICT(id) DO UPDATE SET number=excluded.number, shop=excluded.shop,
                     platform=excluded.platform, warehouse=excluded.warehouse, status=excluded.status,
                     status_name=excluded.status_name, created_at=excluded.created_at,
                     confirmed_at=excluded.confirmed_at, delivered_at=excluded.delivered_at,
                     updated_at=excluded.updated_at""",
                (o["id"], o["number"], o["shop"], o["platform"], o["warehouse"], o["status"], o["status_name"],
                 o["created_at"], o["confirmed_at"], o["delivered_at"], at),
            )
        for order_id, d in details.items():
            old_lines = [r[0] for r in db.execute("SELECT id FROM order_lines WHERE order_id = ?", (order_id,))]
            if old_lines:
                db.execute(f"DELETE FROM order_items WHERE line_id IN ({','.join('?' * len(old_lines))})", old_lines)
                db.execute("DELETE FROM order_lines WHERE order_id = ?", (order_id,))
            for line in d["lines"]:
                db.execute("INSERT INTO order_lines (id, order_id, shop_sku, shop_name, product_number, quantity) "
                           "VALUES (?,?,?,?,?,?)", (line["id"], order_id, line["shop_sku"], line["shop_name"],
                                                     line["product_number"], line["quantity"]))
                for item in line["items"]:
                    db.execute("INSERT OR REPLACE INTO order_items (id, line_id, product_number, product_name, quantity) "
                               "VALUES (?,?,?,?,?)", (item["id"], line["id"], item["product_number"],
                                                      item["product_name"], item["quantity"]))
            # Lines of a finished order won't change: no need to read it again.
            db.execute("UPDATE orders SET detail_read = ? WHERE id = ?", (1 if d.get("final") else 0, order_id))


def orders(since: Optional[str] = None) -> list[dict]:
    """Orders created on or after `since` (ISO date), newest first, each with
    its lines and their items."""
    with connect() as db:
        if since:
            heads = [dict(r) for r in db.execute(
                "SELECT * FROM orders WHERE created_at >= ? ORDER BY created_at DESC", (since,))]
        else:
            heads = [dict(r) for r in db.execute("SELECT * FROM orders ORDER BY created_at DESC")]
        lines = [dict(r) for r in db.execute("SELECT * FROM order_lines")]
        items = [dict(r) for r in db.execute("SELECT * FROM order_items")]
    by_line: dict[str, list[dict]] = {}
    for it in items:
        by_line.setdefault(it["line_id"], []).append(it)
    by_order: dict[str, list[dict]] = {}
    for ln in lines:
        ln["items"] = by_line.get(ln["id"], [])
        by_order.setdefault(ln["order_id"], []).append(ln)
    for h in heads:
        h["lines"] = by_order.get(h["id"], [])
    return heads
