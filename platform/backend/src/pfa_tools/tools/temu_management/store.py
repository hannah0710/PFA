"""The tool's data store: one SQLite file, ~/.pfa-tools/temu_management/temu.db.

- `products`, `listings`: the catalog, from the imported workbook. Re-importing
  updates what the workbook says and never touches what people entered on the
  listings page (dimensions, weight, alive, note).
- `listing_edits`: every change made on the listings page — field, old and new
  value, when — so earlier values can always be looked up.
- `pulls`, `stock`, `sales`: every stock pull, kept (not overwritten), so the
  stock on any earlier day can be read back.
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    batch INTEGER,
    pack TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS listings (
    listing_no INTEGER PRIMARY KEY,
    temu_sku_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    item_no TEXT NOT NULL DEFAULT '',
    batch INTEGER,
    brand TEXT NOT NULL DEFAULT '',
    pack INTEGER,
    type TEXT NOT NULL DEFAULT '',
    components TEXT NOT NULL DEFAULT '[]',
    warning TEXT NOT NULL DEFAULT '',
    length_in REAL,
    width_in REAL,
    height_in REAL,
    weight_lb REAL,
    weight_oz REAL,
    alive INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS listing_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_no INTEGER NOT NULL,
    at TEXT NOT NULL,
    field TEXT NOT NULL,
    old TEXT,
    new TEXT
);
CREATE INDEX IF NOT EXISTS listing_edits_no ON listing_edits (listing_no, at);
CREATE TABLE IF NOT EXISTS pulls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pulled_at TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    skus INTEGER NOT NULL DEFAULT 0,
    found INTEGER NOT NULL DEFAULT 0,
    warnings TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS stock (
    pull_id INTEGER NOT NULL REFERENCES pulls(id),
    sku TEXT NOT NULL,
    retail_sku TEXT NOT NULL,
    warehouse TEXT NOT NULL,
    retail_on_hand REAL NOT NULL DEFAULT 0,
    retail_booking_incoming REAL NOT NULL DEFAULT 0,
    retail_transfer_incoming REAL NOT NULL DEFAULT 0,
    wholesale_on_hand REAL NOT NULL DEFAULT 0,
    wholesale_incoming REAL NOT NULL DEFAULT 0,
    wholesale_locked REAL NOT NULL DEFAULT 0,
    wholesale_locked_expected REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (pull_id, retail_sku, warehouse)
);
CREATE INDEX IF NOT EXISTS stock_sku ON stock (sku, pull_id);
CREATE TABLE IF NOT EXISTS sales (
    pull_id INTEGER NOT NULL REFERENCES pulls(id),
    sku TEXT NOT NULL,
    retail_sku TEXT NOT NULL,
    product_name TEXT NOT NULL DEFAULT '',
    case_rate INTEGER,
    sale_7 REAL NOT NULL DEFAULT 0,
    sale_30 REAL NOT NULL DEFAULT 0,
    avg_7 REAL NOT NULL DEFAULT 0,
    avg_30 REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (pull_id, retail_sku)
);
"""

#: Fields the listings page may change, and their types.
EDITABLE = {
    "length_in": float, "width_in": float, "height_in": float,
    "weight_lb": float, "weight_oz": float, "alive": bool, "note": str,
}

STOCK_FIELDS = (
    "retail_on_hand", "retail_booking_incoming", "retail_transfer_incoming",
    "wholesale_on_hand", "wholesale_incoming", "wholesale_locked", "wholesale_locked_expected",
)

_lock = threading.Lock()


def path() -> Path:
    return tool_dir(TOOL) / "temu.db"


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One connection per call, a transaction around it; writes are serialized."""
    with _lock:
        conn = sqlite3.connect(path())
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.executescript(SCHEMA)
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


def import_workbook(wb: Workbook) -> dict:
    """Upsert the workbook's products and listings. People's entries stay."""
    at = now()
    with connect() as db:
        before = {r[0] for r in db.execute("SELECT listing_no FROM listings")}
        for p in wb.products:
            db.execute(
                """INSERT INTO products (sku, name, brand, batch, pack, imported_at) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(sku) DO UPDATE SET
                     name = CASE WHEN excluded.name != '' THEN excluded.name ELSE products.name END,
                     brand = CASE WHEN excluded.brand != '' THEN excluded.brand ELSE products.brand END,
                     batch = COALESCE(excluded.batch, products.batch),
                     pack = CASE WHEN excluded.pack != '' THEN excluded.pack ELSE products.pack END,
                     imported_at = excluded.imported_at""",
                (p.sku, p.name, p.brand, p.batch, p.pack, at),
            )
        for l in wb.listings:
            comps = json.dumps([{"sku": c.sku, "units": c.units} for c in l.components])
            db.execute(
                """INSERT INTO listings (listing_no, temu_sku_id, name, item_no, batch, brand, pack, type,
                                         components, warning, imported_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(listing_no) DO UPDATE SET
                     temu_sku_id = excluded.temu_sku_id, name = excluded.name, item_no = excluded.item_no,
                     batch = excluded.batch, brand = excluded.brand, pack = excluded.pack, type = excluded.type,
                     components = excluded.components, warning = excluded.warning,
                     imported_at = excluded.imported_at""",
                (l.listing_no, l.temu_sku_id, l.name, l.item_no, l.batch, l.brand, l.pack, l.type,
                 comps, l.warning, at),
            )
    new = {l.listing_no for l in wb.listings}
    return {
        "products": len(wb.products),
        "listings": len(wb.listings),
        "new_listings": len(new - before),
        "updated_listings": len(new & before),
        "warnings": [f"#{l.listing_no} {l.name}: {l.warning}" for l in wb.listings if l.warning],
    }


def products() -> list[dict]:
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM products ORDER BY COALESCE(batch, 99), rowid")]


def listings() -> list[dict]:
    with connect() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM listings ORDER BY listing_no")]
    for r in rows:
        r["components"] = json.loads(r["components"] or "[]")
        r["alive"] = bool(r["alive"])
    return rows


def listing(listing_no: int) -> Optional[dict]:
    return next((l for l in listings() if l["listing_no"] == listing_no), None)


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


def update_listing(listing_no: int, changes: dict) -> dict:
    """Apply the page's edits; each changed field is logged in listing_edits."""
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise ValueError(f"cannot edit: {', '.join(sorted(unknown))}")
    values = {k: _coerce(k, v) for k, v in changes.items()}
    at = now()
    with connect() as db:
        row = db.execute("SELECT * FROM listings WHERE listing_no = ?", (listing_no,)).fetchone()
        if row is None:
            raise KeyError(listing_no)
        changed = {k: v for k, v in values.items() if row[k] != v}
        for k, v in changed.items():
            db.execute(
                "INSERT INTO listing_edits (listing_no, at, field, old, new) VALUES (?,?,?,?,?)",
                (listing_no, at, k, None if row[k] is None else str(row[k]), None if v is None else str(v)),
            )
        if changed:
            sets = ", ".join(f"{k} = ?" for k in changed)
            db.execute(f"UPDATE listings SET {sets}, updated_at = ? WHERE listing_no = ?",
                       (*changed.values(), at, listing_no))
    return listing(listing_no)  # type: ignore[return-value]


def edits(listing_no: Optional[int] = None, limit: int = 500) -> list[dict]:
    with connect() as db:
        if listing_no is None:
            rows = db.execute("SELECT * FROM listing_edits ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = db.execute("SELECT * FROM listing_edits WHERE listing_no = ? ORDER BY id DESC LIMIT ?",
                              (listing_no, limit))
        return [dict(r) for r in rows]


# --- stock pulls ----------------------------------------------------------------------


def save_pull(stock_rows: list[dict], sales_rows: list[dict], requests: int, skus: int, found: int,
              warnings: list[str]) -> int:
    with connect() as db:
        cur = db.execute(
            "INSERT INTO pulls (pulled_at, requests, skus, found, warnings) VALUES (?,?,?,?,?)",
            (now(), requests, skus, found, json.dumps(warnings, ensure_ascii=False)),
        )
        pull_id = cur.lastrowid
        cols = ("sku", "retail_sku", "warehouse", *STOCK_FIELDS)
        db.executemany(
            f"INSERT OR REPLACE INTO stock (pull_id, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
            [(pull_id, *(r.get(c, 0) for c in cols)) for r in stock_rows],
        )
        scols = ("sku", "retail_sku", "product_name", "case_rate", "sale_7", "sale_30", "avg_7", "avg_30")
        db.executemany(
            f"INSERT OR REPLACE INTO sales (pull_id, {', '.join(scols)}) VALUES (?{', ?' * len(scols)})",
            [(pull_id, *(r.get(c) for c in scols)) for r in sales_rows],
        )
    return int(pull_id)


def pulls(limit: int = 60) -> list[dict]:
    with connect() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM pulls ORDER BY id DESC LIMIT ?", (limit,))]
    for r in rows:
        r["warnings"] = json.loads(r["warnings"] or "[]")
    return rows


def pull(pull_id: Optional[int] = None) -> Optional[dict]:
    """A pull with its stock and sales rows (the latest when no id)."""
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
        out["sales"] = [dict(r) for r in db.execute("SELECT * FROM sales WHERE pull_id = ?", (head["id"],))]
    return out


def history(sku: str, limit: int = 60) -> list[dict]:
    """One SKU's stock per pull, newest first: retail / wholesale totals per region."""
    with connect() as db:
        rows = db.execute(
            """SELECT p.id AS pull_id, p.pulled_at, s.warehouse, s.retail_sku,
                      s.retail_on_hand, s.wholesale_on_hand, s.wholesale_incoming,
                      s.retail_booking_incoming + s.retail_transfer_incoming AS retail_incoming
               FROM stock s JOIN pulls p ON p.id = s.pull_id
               WHERE s.sku = ? ORDER BY p.id DESC""",
            (sku,),
        ).fetchall()
    return [dict(r) for r in rows][: limit * 4]
