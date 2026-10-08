"""Command line entry point."""

import json
import webbrowser
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Optional

import httpx
import typer

from restock_advisor import config, orders, pipeline
from restock_advisor.auth import LoginAborted, get_token
from restock_advisor.client import PfaApiError, RestockClient
from restock_advisor.rank import active_count
from restock_advisor.rules import release
from restock_advisor.rules.priority import RANK
from restock_advisor.settings import load as load_settings
from restock_advisor.settings import snapshot as snapshot_settings
from restock_advisor.wash import is_jewelry_row, wash_rows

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
    current = load_settings()

    if replay:
        try:
            raw = pipeline.load(replay)
        except FileNotFoundError as exc:
            _fail(str(exc))
            raise
    else:
        token = _login()
        try:
            raw = pipeline.fetch(
                run_dir / "raw", token, current, top=top, all_products=all_products,
                log=lambda m: typer.echo(m),
            )
        except PfaApiError as exc:
            _fail(_auth_message(exc))
            raise
        except httpx.HTTPError as exc:
            _fail(_network_message(exc))
            raise

    try:
        result = pipeline.compute(raw, current, top=top)
    except ValueError as exc:
        _fail(str(exc))
        raise
    snapshot_settings(current, run_dir)
    xlsx_path, html_path = pipeline.write_reports(result, run_dir)
    _print_summary(result, xlsx_path, html_path)

    if open_report:
        webbrowser.open(html_path.as_uri())


def _print_summary(result: "pipeline.RunResult", xlsx_path: Path, html_path: Path) -> None:
    ranked, decisions, day_mode = result.ranked, result.decisions, result.day_mode
    for note in result.notes:
        typer.secho(f"  {note}", fg=typer.colors.YELLOW)
    if result.order_verdicts:
        typer.echo(
            "  unconfirmed orders: "
            + ", ".join(f"{n} {v}" for v, n in result.order_verdicts.most_common())
        )
    active = active_count(ranked)
    scope = f"top {result.top}" if result.top is not None else "every matching product"
    typer.echo(
        f"\n{len(ranked)} products ({scope}) · {active} sold in the last 7 days"
        f" · {result.jewelry} jewelry excluded"
    )
    if result.stale is not None:
        same, compared, previous_date = result.stale
        typer.secho(
            f"  ⚠ Sales may not have refreshed yet: {same}/{compared} products have "
            f"exactly the same 1/2/7/30-day sales as {previous_date}. "
            "Re-run once the report updates.",
            fg=typer.colors.YELLOW,
            bold=True,
        )
    typer.echo(
        "  latest day "
        + ("recorded" if day_mode.latest_recorded else "NOT recorded — last-2-days used as the latest day")
        + f" · store rhythm ×{day_mode.recent_factor:.2f}"
        + (
            " · " + ", ".join(f"{n} {s}" for s, n in result.statuses.items())
            if result.statuses
            else ""
        )
    )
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
        if result.action_tiers:
            typer.secho(
                "    priority: "
                + ", ".join(
                    f"{n} {tier}"
                    for tier, n in sorted(result.action_tiers.items(), key=lambda kv: RANK[kv[0]])
                ),
                fg=typer.colors.CYAN,
            )
    else:
        typer.secho("  No product tripped a rule.", fg=typer.colors.GREEN)
    if result.px_redirected:
        typer.secho(
            f"  {result.px_redirected} action(s) drew on at least 1 case but the "
            "source is PX-thin — moved to Attention instead of Actions",
            fg=typer.colors.YELLOW,
        )
    for rule, reasons in result.skipped.items():
        if reasons:
            typer.secho(
                f"  skipped ({rule}): "
                + ", ".join(f"{c} {r}" for r, c in sorted(reasons.items())),
                fg=typer.colors.YELLOW,
            )
    if result.hints:
        kinds = Counter(h.kind for h in result.hints)
        typer.secho(
            "  hints: "
            + ", ".join(
                f"{n} " + {
                    release.HINT_PRODUCTION: "production order (wholesale out)",
                    release.HINT_DELISTED: "suspected delisted",
                    release.HINT_DATA: "data anomaly (expected over-locked)",
                    release.HINT_EXPECTED: "expected stock left out (receiving / long overdue)",
                }.get(k, k)
                for k, n in kinds.most_common()
            )
            + " — see the 提示 sheet/panel",
            fg=typer.colors.YELLOW,
        )
    if result.listing:
        typer.secho(
            f"  listing: {len(result.listing)} product/region(s) lock a shipment that "
            "lands after cover runs out — see the Listing 调整 sheet/panel",
            fg=typer.colors.YELLOW,
        )
    if result.attention_tiers:
        typer.secho(
            "  attention: "
            + ", ".join(
                f"{n} {tier}"
                for tier, n in sorted(result.attention_tiers.items(), key=lambda kv: RANK[kv[0]])
            )
            + " — see the Attention sheet/panel",
            fg=typer.colors.YELLOW,
        )
    typer.echo(f"  {xlsx_path}")
    typer.echo(f"  {html_path}")


@app.command()
def web(
    port: int = typer.Option(8765, help="Port for the local web UI."),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the browser."),
) -> None:
    """Start the local web UI (http://127.0.0.1:PORT)."""
    import uvicorn

    from restock_advisor.web.app import create_app

    url = f"http://127.0.0.1:{port}"
    running = _port_owner(port)
    if running == "restock":
        # Already up (another terminal, an earlier run): just show it.
        typer.echo(f"Restock Advisor is already running at {url}")
        if open_browser:
            webbrowser.open(url)
        return
    if running == "other":
        _fail(f"Port {port} is taken by another program. Try: ./restock web --port {port + 1}")
    typer.echo(f"Restock Advisor: {url}  (Ctrl+C to stop)")
    if open_browser:
        import threading

        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


def _port_owner(port: int) -> Optional[str]:
    """None if the port is free, "restock" if Restock Advisor answers there,
    "other" if something else holds it."""
    import socket

    with socket.socket() as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", port)) != 0:
            return None
    try:
        page = httpx.get(f"http://127.0.0.1:{port}/", timeout=2.0).text
    except httpx.HTTPError:
        return "other"
    return "restock" if "Restock Advisor" in page else "other"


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
