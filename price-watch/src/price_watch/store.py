"""SQLite archive of every pull.

Each run stores a full snapshot — every product and all three tiers — rather
than only what changed. At ~4000 SKUs a run that is tiny, and it means any two
dates can be compared later, including tiers and fields nobody is watching yet.
"""

import gzip
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from price_watch.config import DB_PATH, RAW_DIR, WATCH_FIELD, WATCH_TIER
from price_watch.sources import Snapshot

_PRICE_FIELDS = {"case_price", "inner_pack_price", "piece_price", "suggest_retail_price"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    pulled_at     TEXT NOT NULL,
    source        TEXT NOT NULL,
    product_count INTEGER NOT NULL,
    filter_json   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    run_id         INTEGER NOT NULL REFERENCES runs(run_id),
    sku            TEXT NOT NULL,
    product_id     TEXT,
    name           TEXT,
    english_name   TEXT,
    category       TEXT,
    currency       TEXT,
    sale_price     REAL,
    sale_min_price REAL,
    special_price  REAL,
    cost_price     REAL,
    enabled        INTEGER,
    PRIMARY KEY (run_id, sku)
);
CREATE TABLE IF NOT EXISTS prices (
    run_id               INTEGER NOT NULL REFERENCES runs(run_id),
    sku                  TEXT NOT NULL,
    tier                 INTEGER NOT NULL,
    case_price           REAL,
    inner_pack_price     REAL,
    piece_price          REAL,
    suggest_retail_price REAL,
    update_time          TEXT,
    operator_id          TEXT,
    PRIMARY KEY (run_id, sku, tier)
);
CREATE INDEX IF NOT EXISTS prices_by_sku ON prices (sku, tier, run_id);
CREATE TABLE IF NOT EXISTS operators (
    operator_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL
);
"""


@dataclass
class Run:
    run_id: int
    pulled_at: str
    source: str
    product_count: int


@dataclass
class SkuPrice:
    """One product's watched price within one run."""

    sku: str
    product_id: str
    name: str
    english_name: str
    category: str
    currency: str
    price: Optional[float]
    update_time: Optional[str]
    operator_id: Optional[str]


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def save_snapshot(conn: sqlite3.Connection, snapshot: Snapshot, pulled_at: str) -> int:
    """Archive one pull atomically and return its run id."""
    with conn:
        cursor = conn.execute(
            "INSERT INTO runs (pulled_at, source, product_count, filter_json) "
            "VALUES (?, ?, ?, ?)",
            (
                pulled_at,
                snapshot.source,
                len(snapshot.products),
                json.dumps(snapshot.filter_, ensure_ascii=False, sort_keys=True),
            ),
        )
        run_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id, p.sku, p.product_id, p.name, p.english_name, p.category,
                    p.currency, p.sale_price, p.sale_min_price, p.special_price,
                    p.cost_price, int(p.enabled),
                )
                for p in snapshot.products
            ],
        )
        conn.executemany(
            "INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id, t.sku, t.tier, t.case_price, t.inner_pack_price,
                    t.piece_price, t.suggest_retail_price, t.update_time, t.operator_id,
                )
                for t in snapshot.prices
            ],
        )
    return run_id


def save_raw(snapshot: Snapshot, pulled_at: str, raw_dir: Path = RAW_DIR) -> Path:
    """Keep the untouched API rows, in case a field is wanted retroactively."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{pulled_at.replace(':', '').replace(' ', 'T')}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"filter": snapshot.filter_, "rows": snapshot.raw_rows}, handle, ensure_ascii=False)
    return path


def _run(row: sqlite3.Row) -> Run:
    return Run(row["run_id"], row["pulled_at"], row["source"], row["product_count"])


def list_runs(conn: sqlite3.Connection) -> list[Run]:
    return [_run(r) for r in conn.execute("SELECT * FROM runs ORDER BY run_id")]


def get_run(conn: sqlite3.Connection, run_id: int) -> Optional[Run]:
    row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return _run(row) if row else None


def previous_run(conn: sqlite3.Connection, run_id: int) -> Optional[Run]:
    row = conn.execute(
        "SELECT * FROM runs WHERE run_id < ? ORDER BY run_id DESC LIMIT 1", (run_id,)
    ).fetchone()
    return _run(row) if row else None


def resolve_run(conn: sqlite3.Connection, ref: str) -> Optional[Run]:
    """A run by id ("3") or by date ("2026-10-07" → that day's last run)."""
    if ref.isdigit():
        return get_run(conn, int(ref))
    row = conn.execute(
        "SELECT * FROM runs WHERE pulled_at LIKE ? ORDER BY run_id DESC LIMIT 1",
        (ref + "%",),
    ).fetchone()
    return _run(row) if row else None


def load_watched(conn: sqlite3.Connection, run_id: int) -> dict[str, SkuPrice]:
    """{sku: watched price} for every product in a run, priced or not."""
    assert WATCH_FIELD in _PRICE_FIELDS, WATCH_FIELD
    rows = conn.execute(
        f"""
        SELECT p.sku, p.product_id, p.name, p.english_name, p.category, p.currency,
               t.{WATCH_FIELD} AS price, t.update_time, t.operator_id
        FROM products p
        LEFT JOIN prices t
               ON t.run_id = p.run_id AND t.sku = p.sku AND t.tier = ?
        WHERE p.run_id = ?
        """,
        (WATCH_TIER, run_id),
    )
    return {
        r["sku"]: SkuPrice(
            sku=r["sku"],
            product_id=r["product_id"] or "",
            name=r["name"] or "",
            english_name=r["english_name"] or "",
            category=r["category"] or "",
            currency=r["currency"] or "",
            price=r["price"],
            update_time=r["update_time"],
            operator_id=r["operator_id"],
        )
        for r in rows
    }


def sku_history(conn: sqlite3.Connection, sku: str) -> list[sqlite3.Row]:
    """Every archived tier price for one SKU, oldest run first."""
    return conn.execute(
        """
        SELECT r.run_id, r.pulled_at, t.tier, t.case_price, t.inner_pack_price,
               t.piece_price, t.suggest_retail_price, t.update_time
        FROM prices t JOIN runs r ON r.run_id = t.run_id
        WHERE t.sku = ?
        ORDER BY r.run_id, t.tier
        """,
        (sku,),
    ).fetchall()


def save_operators(conn: sqlite3.Connection, names: dict[str, str]) -> None:
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO operators (operator_id, name) VALUES (?, ?)",
            list(names.items()),
        )


def operator_names(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["operator_id"]: r["name"] for r in conn.execute("SELECT * FROM operators")}
