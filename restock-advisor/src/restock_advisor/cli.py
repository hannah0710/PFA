"""Command line entry point."""

import json
import webbrowser
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Optional

import httpx
import typer

from restock_advisor import config, orders, same_product, units, velocity
from restock_advisor.auth import LoginAborted, get_token
from restock_advisor.client import PfaApiError, RestockClient
from restock_advisor.products import attach as attach_master
from restock_advisor.products import parse_products
from restock_advisor.products import slim as slim_products
from restock_advisor.rank import active_count, top_n
from restock_advisor.report.html import write_html
from restock_advisor.report.workbook import build_manifest, write_workbook
from restock_advisor.rules import engine
from restock_advisor.rules import lock_cover, release
from restock_advisor.rules.priority import (
    PX,
    RANK,
    assess_priorities,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
    priority_for_decision,
)
from restock_advisor.rules.retail_cover import blocked_summary
from restock_advisor.wash import (
    exclude_jewelry,
    is_jewelry_row,
    warehouse_names,
    wash_rows,
)

app = typer.Typer(add_completion=False, help="PFA restock analysis pull + data wash")


@app.callback()
def main() -> None:
    """Pull the sales/restock analysis report and wash it into decisions."""
    # Present so Typer keeps subcommand dispatch even while only one command
    # exists — without it `restock dump-schema` is parsed as a stray argument.


def _fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def _auth_message(exc: PfaApiError) -> str:
    if exc.is_auth_error:
        return "Session expired — run the command again and log in."
    return f"The API rejected the request — {exc}"


def _network_message(exc: httpx.HTTPError) -> str:
    # RestockClient already retries a timeout or dropped connection a couple
    # of times on its own (see client.py) — reaching here means it gave up,
    # most likely because a full, uncapped pull is a genuinely heavy query.
    return (
        f"Couldn't reach biz.pfa.com ({exc.__class__.__name__}: {exc}). "
        "This can happen on a large, uncapped pull (no --top) if the query "
        "takes too long, or from a flaky connection. Try again, or add "
        "--top to pull a smaller slice first."
    )


def _login() -> str:
    try:
        return get_token()
    except LoginAborted as exc:
        _fail(str(exc))
        raise  # unreachable; keeps type checkers happy


@app.command()
def run(
    top: Optional[int] = typer.Option(
        None,
        help="Limit the report to the top N sellers by last-7-day qty. "
        "Omit to cover every matching product — the default.",
    ),
    out_dir: Optional[Path] = typer.Option(
        None, "--out-dir", help="Where to write the run folder (default: ./out)."
    ),
    replay: Optional[Path] = typer.Option(
        None,
        help="Re-wash a previous run's raw/ folder instead of logging in and fetching.",
    ),
    open_report: bool = typer.Option(
        True, "--open/--no-open", help="Open the HTML report when finished."
    ),
    all_products: bool = typer.Option(
        False,
        "--all",
        help="Fetch every matching product even when --top caps the report "
        "(gives an accurate total-available count without widening the "
        "report). Has no effect without --top — without it, every run "
        "already fetches everything.",
    ),
) -> None:
    """Log in, pull the report, wash it, and write the run folder."""
    run_dir = (out_dir or config.OUT_DIR) / date.today().isoformat()
    raw_dir = run_dir / "raw"

    if replay:
        rows, total, filter_, source = _load_replay(replay)
        raw_dir = replay if replay.is_dir() else replay.parent
        raw_arrivals = _read_arrivals_file(raw_dir)
        master_rows = _read_products_file(raw_dir)
        raw_orders = _read_json(raw_dir / "orders.json")
    else:
        rows, total, filter_, source, raw_arrivals, master_rows, raw_orders = _gather(
            top, all_products, raw_dir
        )

    if not rows:
        _fail("No rows came back — nothing to report.")

    # A report pulled before the page refreshes carries yesterday's sales
    # (2026-10-07, 08:46). Nothing in the figures themselves gives that away,
    # so compare with the last pull before this one.
    stale = _stale_check(rows, raw_dir)

    products, jewelry = exclude_jewelry(wash_rows(rows))
    # Origin decides which way a product may cross regions (R4). Without the
    # master — an older replay, or a failed pull — R4 simply finds no lane.
    if master_rows is not None:
        by_id, by_number = attach_master(products, parse_products(master_rows))
        unmatched = len(products) - by_id - by_number
        if unmatched:
            typer.secho(
                f"  {unmatched} product(s) not found in the product master — "
                "no origin, so no cross-region transfer for them",
                fg=typer.colors.YELLOW,
            )
    else:
        typer.secho(
            "  No product master (raw/products.json) — cross-region transfers skipped.",
            fg=typer.colors.YELLOW,
        )
    # Interchangeable SKUs become one row before anything sizes demand; their
    # decisions are handed back to real SKUs at the end (same_product.py).
    products, members_of, merge_problems = same_product.merge(products)
    for problem in merge_problems:
        typer.secho(f"  {problem}", fg=typer.colors.YELLOW)
    # Store-wide, so before the --top cut: whether the latest day was
    # recorded and the rhythm factors depend on every product pulled.
    day_mode = velocity.apply(products)
    ranked = top_n(products, top)
    warehouses = warehouse_names(products)

    arrivals = same_product.merge_arrivals(_parse_arrivals(raw_arrivals), members_of)
    # Unconfirmed wholesale orders per SKU x region (DC Temu excluded), for
    # release rule 2a. Without them 2a can't be checked and doesn't fire.
    uncommitted: Optional[dict[str, float]] = None
    if raw_orders is None:
        typer.secho(
            "  Release 2a (wholesale out) skipped — no unconfirmed-order data (raw/orders.json).",
            fg=typer.colors.YELLOW,
        )
    else:
        counted, verdicts = orders.assess(raw_orders)
        uncommitted = same_product.merge_region_totals(counted, members_of)
        if verdicts:
            typer.echo(
                "  unconfirmed orders: "
                + ", ".join(f"{n} {v}" for v, n in verdicts.most_common())
            )
    # Rules size stock in the units it moves in: bundles in singles, flavour
    # families through each flavour (units.py). Reports keep `ranked`.
    rule_products, fams = units.for_rules(ranked, products)
    arrivals = units.scale_arrivals(arrivals, ranked)
    uncommitted = units.scale_totals(uncommitted, ranked)
    all_decisions = units.collapse(
        engine.run(
            rule_products, warehouses, expected_arrivals=arrivals,
            uncommitted_wholesale=uncommitted,
        ),
        fams,
    )
    # Shortfalls with nothing locked at that warehouse can't be transferred, so
    # they're left out of the output; the count keeps a short action list from
    # reading as "little to do".
    # Kept per rule: "nothing locked" means different things to a rule that
    # moves locked stock and one that creates locks.
    skipped = {
        "replenish": blocked_summary(rule_products, warehouses),
        "lock": lock_cover.blocked_summary(rule_products, warehouses, arrivals),
    }

    # Urgency tiers, layered on top of the same R1/R2 assessments the engine
    # just ran — see rules/priority.py for what PX means and why it isn't
    # "more urgent than P0".
    priorities = units.dedupe_priorities(
        assess_priorities(rule_products, warehouses, expected_arrivals=arrivals), fams
    )
    priority_index = index_by_product_region(priorities)

    # A decision can be real (something rounded up to a case) and still be
    # PX — the region's raw source is too thin to matter even fully drained.
    # That's the same "this lever doesn't fix it" problem PX names everywhere
    # else, so it's held out of Actions and reported on Attention instead,
    # next to the blocked rows (see rules/priority.py, `needs_attention`).
    decisions = [
        d for d in all_decisions if priority_for_decision(d, priority_index) != PX
    ]
    px_redirected = len(all_decisions) - len(decisions)
    # A merged product's decisions go back to the SKUs that hold the stock,
    # each keeping the tier the merged row was judged at.
    decisions = same_product.split_decisions(
        decisions, members_of, lambda d: priority_for_decision(d, priority_index)
    )

    # Locks leaning on a shipment that lands after cover runs out. Taken from
    # every decision, PX ones included: they're held out of Actions, but the
    # stockout — and the listing that needs adjusting through it — is the same.
    listing = lock_cover.listing_alerts(all_decisions)
    # Production-order and suspected-delisted hints (R3) — for a person, not
    # the ERP, so they get their own sheet rather than Actions rows.
    hints = units.dedupe_hints(
        release.release_hints(
            rule_products, warehouses, expected_arrivals=arrivals,
            uncommitted_wholesale=uncommitted,
        ),
        fams,
    )

    action_tiers = decision_tier_counts(decisions, priority_index)
    attention_tiers = attention_tier_counts(priorities)

    manifest = build_manifest(
        products=ranked,
        warehouses=warehouses,
        total_available=total,
        active=active_count(ranked),
        top_n=top if top is not None else "all (no limit)",
        jewelry_excluded=jewelry,
        stale_sales=stale,
        day_mode=day_mode,
        status_counts=_status_counts(ranked),
        filter_=json.dumps(filter_, sort_keys=True),
        source=source,
        decisions=len(decisions),
        blocked={
            f"{rule}: {reason}": count
            for rule, reasons in skipped.items()
            for reason, count in sorted(reasons.items())
        },
        priority_counts={
            **{f"Actions {tier}": n for tier, n in action_tiers.items() if tier},
            **{f"Attention {tier}": n for tier, n in attention_tiers.items() if tier},
        },
        listing_alerts=len(listing),
    )

    xlsx_path = write_workbook(
        run_dir / "decisions.xlsx",
        ranked,
        warehouses,
        decisions,
        manifest,
        priorities,
        listing,
        hints,
    )
    html_path = write_html(
        run_dir / "report.html",
        ranked,
        decisions,
        source=source,
        total_available=total,
        active=active_count(ranked),
        priorities=priorities,
        listing=listing,
        hints=hints,
    )

    active = active_count(ranked)
    scope = f"top {top}" if top is not None else "every matching product"
    typer.echo(
        f"\n{len(ranked)} products ({scope}) · {active} sold in the last 7 days"
        f" · {jewelry} jewelry excluded"
    )
    if stale is not None:
        same, compared, previous_date = stale
        typer.secho(
            f"  ⚠ Sales may not have refreshed yet: {same}/{compared} products have "
            f"exactly the same 1/2/7/30-day sales as {previous_date}. "
            "Re-run once the report updates.",
            fg=typer.colors.YELLOW,
            bold=True,
        )
    statuses = _status_counts(ranked)
    typer.echo(
        "  latest day "
        + ("recorded" if day_mode.latest_recorded else "NOT recorded — last-2-days used as the latest day")
        + f" · store rhythm ×{day_mode.recent_factor:.2f}"
        + (
            " · " + ", ".join(f"{n} {s}" for s, n in statuses.items())
            if statuses
            else ""
        )
    )
    if active < len(ranked):
        typer.secho(
            f"  {len(ranked) - active} of them had no sales in the last 7 days — "
            "the catalog ran out of sellers before the cutoff.",
            fg=typer.colors.YELLOW,
        )
    if decisions or px_redirected:
        if decisions:
            flagged = len({d.product_id for d in decisions})
            typer.secho(
                f"  {len(decisions)} actions across {flagged} products"
                f" · {sum(d.quantity or 0 for d in decisions):,.0f} pcs",
                fg=typer.colors.CYAN,
            )
            for action, count in Counter(d.action for d in decisions).most_common():
                rows_for = [d for d in decisions if d.action == action]
                where = Counter(d.to_warehouse for d in rows_for).most_common()
                typer.secho(
                    f"    {action}: {count} ("
                    + ", ".join(f"{n} {w}" for w, n in where)
                    + f") · {sum(d.quantity or 0 for d in rows_for):,.0f} pcs",
                    fg=typer.colors.CYAN,
                )
            if action_tiers:
                typer.secho(
                    "    priority: "
                    + ", ".join(
                        f"{n} {tier}"
                        for tier, n in sorted(action_tiers.items(), key=lambda kv: RANK[kv[0]])
                    ),
                    fg=typer.colors.CYAN,
                )
            review = [d for d in decisions if d.needs_review]
            if review:
                typer.secho(
                    f"    {len(review)} need a human check — see the Reason column",
                    fg=typer.colors.YELLOW,
                )
        if px_redirected:
            typer.secho(
                f"  {px_redirected} action(s) drew on at least 1 case but the "
                "source is PX-thin (wouldn't cover a week even fully drained) — "
                "moved to Attention instead of Actions",
                fg=typer.colors.YELLOW,
            )
    elif engine.REGISTRY:
        typer.secho("  No product tripped a rule.", fg=typer.colors.GREEN)
    else:
        typer.secho(
            "  No decision rules configured yet; Actions sheet is empty by design.",
            fg=typer.colors.YELLOW,
        )
    for rule, reasons in skipped.items():
        if reasons:
            typer.secho(
                f"  skipped ({rule}): "
                + ", ".join(
                    f"{count} {reason}" for reason, count in sorted(reasons.items())
                ),
                fg=typer.colors.YELLOW,
            )
    if hints:
        kinds = Counter(h.kind for h in hints)
        typer.secho(
            "  hints: "
            + ", ".join(
                f"{n} " + {
                    release.HINT_PRODUCTION: "production order (wholesale out)",
                    release.HINT_DELISTED: "suspected delisted",
                    release.HINT_DATA: "data anomaly (expected over-locked)",
                }.get(k, k)
                for k, n in kinds.most_common()
            )
            + " — see the 提示 sheet/panel",
            fg=typer.colors.YELLOW,
        )
    if listing:
        typer.secho(
            f"  listing: {len(listing)} product/region(s) lock a shipment that "
            "lands after cover runs out — adjust the live-stream listing "
            "(see the Listing 调整 sheet/panel)",
            fg=typer.colors.YELLOW,
        )
    if attention_tiers:
        typer.secho(
            "  attention (blocked, or PX even though something moved): "
            + ", ".join(
                f"{n} {tier}"
                for tier, n in sorted(attention_tiers.items(), key=lambda kv: RANK[kv[0]])
            )
            + " — see the Attention sheet/panel",
            fg=typer.colors.YELLOW,
        )
    typer.echo(f"  {xlsx_path}")
    typer.echo(f"  {html_path}")

    if open_report:
        webbrowser.open(html_path.as_uri())


def _stale_check(rows: list[dict], raw_dir: Path) -> Optional[tuple[int, int, str]]:
    """(same, compared, previous date) when sales look unrefreshed, else None.

    "Previous" is the latest dated run folder before this one's — for a
    replay, before the replayed date, so replaying 10-07 compares with 10-06.
    """
    run_folder = raw_dir.resolve().parent
    this_date, out_root = run_folder.name, run_folder.parent
    candidates = sorted(
        d for d in out_root.glob("????-??-??")
        if d.name < this_date and (d / "raw" / "rows.json").exists()
    )
    if not candidates:
        return None
    previous_dir = candidates[-1]
    payload = json.loads((previous_dir / "raw" / "rows.json").read_text(encoding="utf-8"))
    same, compared = velocity.stale_sales(rows, payload.get("rows") or [])
    if not velocity.looks_stale(same, compared):
        return None
    return same, compared, previous_dir.name


def _status_counts(products) -> dict[str, int]:
    """Non-normal velocity statuses, for the summary line and Run Info."""
    counts = Counter(
        p.velocity.status for p in products if p.velocity is not None
    )
    return {
        status: counts[status]
        for status in (velocity.DELISTED, velocity.SLOWING, velocity.SURGING)
        if counts[status]
    }


def _gather(
    top: Optional[int], all_products: bool, raw_dir: Path
) -> tuple[list[dict], int, dict, str, dict, Optional[list[dict]], Optional[dict]]:
    """Everything the run needs from the portal, on one login.

    The arrival lookup depends on which products are short, so it has to happen
    after the rows are washed — but inside the same session, or the user would
    be asked to log in twice.
    """
    token = _login()
    raw_dir.mkdir(parents=True, exist_ok=True)
    try:
        with RestockClient(token) as client:
            filter_ = client.base_filter()
            (raw_dir / "model.json").write_text(
                json.dumps(client.fetch_model(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            # No --top means the report itself is uncapped, so there is no
            # reason to fetch only a page of it — get everything, the same
            # way --all does when --top is set.
            if all_products or top is None:
                rows = client.fetch_all(filter_=filter_)
                total = len(rows)
            else:
                rows, total = client.fetch_top(
                    top, filter_=filter_, skip=is_jewelry_row
                )

            # Saved before anything parses it: replayable offline, and an audit
            # trail for a decision someone later disputes.
            (raw_dir / "rows.json").write_text(
                json.dumps(
                    {"total": total, "filter": filter_, "rows": rows},
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            arrivals = _fetch_arrivals(client, rows, top, raw_dir)
            master = _fetch_products(client, raw_dir)
            raw_orders = _fetch_orders(client, rows, top, master, raw_dir)
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise
    except httpx.HTTPError as exc:
        _fail(_network_message(exc))
        raise

    return rows, total, filter_, "biz.pfa.com live pull", arrivals, master, raw_orders


def _fetch_orders(
    client: RestockClient,
    rows: list[dict],
    top: Optional[int],
    master: Optional[list[dict]],
    raw_dir: Path,
) -> Optional[dict]:
    """Unconfirmed orders for the SKUs where release rule 2a could fire.

    Only those — wholesale under a case, e-com over 45 days — so tens of
    products, each queried per (company, warehouse) in its region. A failure
    costs 2a only, so it's reported and the run goes on.
    """
    products = exclude_jewelry(wash_rows(rows))[0]
    if master is not None:
        attach_master(products, parse_products(master))
    merged, members_of, _ = same_product.merge(products)
    velocity.apply(merged)
    ranked = top_n(merged, top)
    candidates = release.order_lookup_candidates(ranked, warehouse_names(ranked))
    # A merged candidate is looked up per member SKU.
    by_id = {p.product_id: p for p in products}
    targets: set[tuple[str, str]] = set()
    for pid, region in candidates:
        for member in members_of.get(pid) or [by_id[pid]]:
            targets.add((member.product_id, region))
    raw: dict = {
        "as_of": date.today().isoformat(),
        "dc_temu_customer_id": None,
        "orders": {},
        "details": {},
        "products": {},
    }
    if not targets:
        return raw

    typer.echo(f"Fetching unconfirmed orders for {len({p for p, _ in targets})} products…")
    try:
        customer = client.find_customer(config.DC_TEMU_CUSTOMER_CODE)
        raw["dc_temu_customer_id"] = customer.get("id") if customer else None
        if customer is None:
            typer.secho(
                f"  DC Temu (code {config.DC_TEMU_CUSTOMER_CODE}) not found — excluding by name",
                fg=typer.colors.YELLOW,
            )
        first = by_id[next(iter(targets))[0]]
        warehouses = [
            w for w in client.order_warehouses(first.wholesale_product_id)
            if w.get("name") in config.ORDER_WAREHOUSE_REGION
        ]
        for product_id, region in sorted(targets):
            product = by_id[product_id]
            if not product.wholesale_product_id:
                continue
            for w in warehouses:
                if config.ORDER_WAREHOUSE_REGION[w["name"]] != region:
                    continue
                raw["orders"][f"{product_id}|{w['name']}"] = client.fetch_wait_auditing_orders(
                    product.wholesale_product_id, w["corpId"], w["warehouseId"]
                )
            raw["products"][product_id] = {
                "wholesale_product_id": product.wholesale_product_id,
                "unit_price": product.unit_price,
            }
        # Prices only for orders still in the running: not DC Temu, not long
        # overdue. One call per order, shared across its SKUs.
        as_of = date.fromisoformat(raw["as_of"])
        pending = {
            o["id"]
            for rows_ in raw["orders"].values()
            for o in rows_
            if o.get("id") and orders.needs_details(o, raw, as_of)
        }
        for order_id in sorted(pending):
            raw["details"][order_id] = client.fetch_order_details(order_id)
    except (PfaApiError, httpx.HTTPError) as exc:
        typer.secho(
            f"  unconfirmed-order lookup failed ({exc}) — release 2a skipped",
            fg=typer.colors.YELLOW,
        )
        return None

    (raw_dir / "orders.json").write_text(
        json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return raw


def _read_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fetch_products(client: RestockClient, raw_dir: Path) -> Optional[list[dict]]:
    """The product master, for origin. A failure here only costs R4 — the rest
    of the run doesn't need it — so it's reported and the run goes on."""
    typer.echo("Fetching the product master (origin)…")
    try:
        master = client.fetch_products()
    except (PfaApiError, httpx.HTTPError) as exc:
        typer.secho(
            f"  product master unavailable ({exc}) — cross-region transfers skipped",
            fg=typer.colors.YELLOW,
        )
        return None
    master = slim_products(master)
    (raw_dir / "products.json").write_text(
        json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return master


def _read_products_file(raw_dir: Path) -> Optional[list[dict]]:
    path = raw_dir / "products.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fetch_arrivals(
    client: RestockClient, rows: list[dict], top: Optional[int], raw_dir: Path
) -> dict:
    """Delivery dates for the products that might lock expected stock.

    Only products short of cover at a warehouse holding expected stock — tens of
    calls, not hundreds. Saved beside the rows so `--replay` reproduces the same
    decisions.
    """
    products = exclude_jewelry(wash_rows(rows))[0]
    merged, members_of, _ = same_product.merge(products)
    velocity.apply(merged)
    ranked = top_n(merged, top)
    warehouses = warehouse_names(ranked)
    candidates = same_product.member_lookup_targets(
        lock_cover.arrival_lookup_candidates(ranked, warehouses), members_of
    )
    if not candidates:
        return {}

    by_id = {p.product_id: p for p in products}
    typer.echo(f"Fetching arrival dates for {len(candidates)} products…")
    raw: dict[str, list[dict]] = {}
    for product_id, warehouse in sorted(candidates):
        product = by_id[product_id]
        try:
            raw[f"{product_id}|{warehouse}"] = client.fetch_expected_arrivals(
                product_id, product.sku, product.warehouses[warehouse].warehouse_id
            )
        except (PfaApiError, httpx.HTTPError) as exc:
            # One bad lookup shouldn't sink the run: without a date the rule
            # falls back to locking stock on hand, and says so. (The client
            # already retries a timeout a couple of times on its own — this
            # only catches one that didn't recover.)
            typer.secho(
                f"  arrival lookup failed for {product.sku} at {warehouse} ({exc})",
                fg=typer.colors.YELLOW,
            )

    (raw_dir / "arrivals.json").write_text(
        json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return raw


def _read_arrivals_file(raw_dir: Path) -> dict:
    path = raw_dir / "arrivals.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_arrivals(raw: dict) -> dict:
    return {
        key: [lock_cover.parse_arrival(row) for row in rows]
        for key, rows in raw.items()
    }


def _load_replay(replay: Path) -> tuple[list[dict], int, dict, str]:
    path = replay / "rows.json" if replay.is_dir() else replay
    if not path.exists():
        _fail(f"No saved rows at {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return (
        payload.get("rows") or [],
        payload.get("total") or 0,
        payload.get("filter") or {},
        f"replay of {path}",
    )


@app.command("dump-schema")
def dump_schema(
    rows: int = typer.Option(1, help="How many rows to print."),
    out: Optional[Path] = typer.Option(
        None, help="Write the raw JSON here instead of printing it."
    ),
) -> None:
    """Print raw rows straight from the API, to check the field mapping.

    Used to verify the field names in README.md against a live response before
    anything else relies on them.
    """
    token = _login()
    try:
        with RestockClient(token) as client:
            batch, total = client.fetch_page(page=1, page_size=max(rows, 1))
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise
    except httpx.HTTPError as exc:
        _fail(_network_message(exc))
        raise

    payload = {"total": total, "rows": batch[:rows]}
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        typer.echo(f"Wrote {out} ({total} rows available)")
    else:
        typer.echo(text)


@app.command("dump-products")
def dump_products(
    rows: int = typer.Option(3, help="How many sample master rows to print."),
    out: Optional[Path] = typer.Option(
        None, help="Also write the whole product master here as JSON."
    ),
) -> None:
    """Pull the product master and check it joins onto the restock report.

    Prints sample rows, how many report products matched by
    `wholesaleProductId` vs by SKU, and the origin values seen — the
    cross-region rules depend on all three.
    """
    from collections import Counter as _Counter

    from restock_advisor.products import attach, parse_products

    token = _login()
    try:
        with RestockClient(token) as client:
            report_rows, _ = client.fetch_top(
                200, filter_=client.base_filter(), skip=is_jewelry_row
            )
            master_rows = client.fetch_products()
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise
    except httpx.HTTPError as exc:
        _fail(_network_message(exc))
        raise

    for row in master_rows[:rows]:
        typer.echo(json.dumps(row, indent=2, ensure_ascii=False)[:2000])
    typer.echo(f"\n{len(master_rows)} master rows")

    products = wash_rows(report_rows)
    by_id, by_number = attach(products, parse_products(master_rows))
    typer.echo(
        f"Join onto the top {len(products)} report rows: {by_id} by wholesaleProductId, "
        f"{by_number} by SKU, {len(products) - by_id - by_number} unmatched"
    )
    origins = _Counter(p.origin or "(blank)" for p in products)
    typer.echo("Origins among them: " + ", ".join(f"{o} {n}" for o, n in origins.most_common()))

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(master_rows, indent=2, ensure_ascii=False), encoding="utf-8")
        typer.echo(f"Wrote {out}")


@app.command("dump-orders")
def dump_orders(
    products: int = typer.Option(5, help="How many products with uncommitted stock to check."),
    out: Path = typer.Option(
        config.OUT_DIR / "_dump" / "orders.json", help="Where to write the raw responses."
    ),
) -> None:
    """Check that unconfirmed orders add up to the sale-stock page's numbers.

    For products the sale-stock grid shows with uncommitted quantity, sums
    the Wait Auditing orders per warehouse and prints them next to the page's
    quantityUncommit, then the same with DC Temu taken out — what release
    rule 2a will use. Also confirms the DC Temu customer is found by code.
    """
    token = _login()
    dump: dict = {"products": []}
    try:
        with RestockClient(token) as client:
            customer = client.find_customer(config.DC_TEMU_CUSTOMER_CODE)
            dump["dc_temu_customer"] = customer
            dc_id = customer.get("id") if customer else None
            typer.echo(
                f"DC Temu (code {config.DC_TEMU_CUSTOMER_CODE}): "
                + (f"{customer.get('name')} · id {dc_id}" if customer else "NOT FOUND")
            )
            rows, _, _ = client.fetch_sale_stock_page(page_size=100)
            picked = [
                r for r in rows
                if any((s.get("quantityUncommit") or 0) > 0 for s in r.get("stocks") or [])
            ][:products]
            if not picked:
                typer.echo("No product with uncommitted stock on the first page.")
            warehouses = (
                [w for w in client.order_warehouses(picked[0]["id"])
                 if w.get("name") in config.ORDER_WAREHOUSE_REGION]
                if picked else []
            )
            for r in picked:
                typer.echo(f"\n{r.get('number')}")
                page_uncommit = {s.get("warehouseName"): s.get("quantityUncommit") or 0 for s in r.get("stocks") or []}
                entry = {"number": r.get("number"), "id": r.get("id"), "page_uncommit": page_uncommit, "orders": {}}
                for w in warehouses:
                    rows_w = client.fetch_wait_auditing_orders(r["id"], w["corpId"], w["warehouseId"])
                    entry["orders"][w["name"]] = rows_w
                    total = sum(float(o.get("quantityTotal") or 0) for o in rows_w)
                    wholesale = sum(
                        float(o.get("quantityTotal") or 0) for o in rows_w
                        if not orders.is_dc_temu(o, dc_id)
                    )
                    page = page_uncommit.get(w["name"], "—")
                    typer.echo(
                        f"  {w['name']:<12} page uncommitted {page!s:>7} · "
                        f"Wait Auditing orders {total:>7,.0f} ({len(rows_w)}) · "
                        f"without DC Temu {wholesale:>7,.0f}"
                    )
                    for o in rows_w[:5]:
                        typer.echo(
                            f"      {o.get('number')} | {o.get('customerName')} | "
                            f"{o.get('statusName')} | {o.get('quantityTotal')}"
                        )
                dump["products"].append(entry)
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise
    except httpx.HTTPError as exc:
        _fail(_network_message(exc))
        raise

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dump, indent=2, ensure_ascii=False), encoding="utf-8")
    typer.echo(f"\nWrote {out}")


if __name__ == "__main__":
    app()
