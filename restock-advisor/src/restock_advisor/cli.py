"""Command line entry point."""

import json
import webbrowser
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Optional

import typer

from restock_advisor import config
from restock_advisor.auth import LoginAborted, get_token
from restock_advisor.client import PfaApiError, RestockClient
from restock_advisor.rank import active_count, top_n
from restock_advisor.report.html import write_html
from restock_advisor.report.workbook import build_manifest, write_workbook
from restock_advisor.rules import engine
from restock_advisor.rules.retail_cover import blocked_summary
from restock_advisor.wash import warehouse_names, wash_rows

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


def _login() -> str:
    try:
        return get_token()
    except LoginAborted as exc:
        _fail(str(exc))
        raise  # unreachable; keeps type checkers happy


@app.command()
def run(
    top: int = typer.Option(
        config.DEFAULT_TOP_N, help="How many top sellers to report on."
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
        help="Fetch every matching product, not just the top N (slower; the "
        "report still covers the top N).",
    ),
) -> None:
    """Log in, pull the report, wash it, and write the run folder."""
    run_dir = (out_dir or config.OUT_DIR) / date.today().isoformat()
    raw_dir = run_dir / "raw"

    if replay:
        rows, total, filter_, source = _load_replay(replay)
    else:
        rows, total, filter_, source = _fetch(top, all_products, raw_dir)

    if not rows:
        _fail("No rows came back — nothing to report.")

    products = wash_rows(rows)
    ranked = top_n(products, top)
    warehouses = warehouse_names(products)
    decisions = engine.run(ranked, warehouses)
    # Shortfalls with nothing locked at that warehouse can't be transferred, so
    # they're left out of the output; the count keeps a short action list from
    # reading as "little to do".
    blocked = blocked_summary(ranked, warehouses)

    manifest = build_manifest(
        products=ranked,
        warehouses=warehouses,
        total_available=total,
        active=active_count(ranked),
        top_n=top,
        filter_=json.dumps(filter_, sort_keys=True),
        source=source,
        decisions=len(decisions),
        blocked=blocked,
    )

    xlsx_path = write_workbook(
        run_dir / "decisions.xlsx", ranked, warehouses, decisions, manifest
    )
    html_path = write_html(
        run_dir / "report.html",
        ranked,
        decisions,
        source=source,
        total_available=total,
        active=active_count(ranked),
    )

    active = active_count(ranked)
    typer.echo(f"\n{len(ranked)} products · {active} sold in the last 7 days")
    if active < len(ranked):
        typer.secho(
            f"  {len(ranked) - active} of them had no sales in the last 7 days — "
            "the catalog ran out of sellers before the cutoff.",
            fg=typer.colors.YELLOW,
        )
    if decisions:
        flagged = len({d.product_id for d in decisions})
        by_warehouse = Counter(d.to_warehouse for d in decisions)
        breakdown = ", ".join(
            f"{count} {warehouse}" for warehouse, count in by_warehouse.most_common()
        )
        typer.secho(
            f"  {len(decisions)} actions across {flagged} products ({breakdown})"
            f" · {sum(d.quantity or 0 for d in decisions):,.0f} pcs",
            fg=typer.colors.CYAN,
        )
    elif engine.REGISTRY:
        typer.secho("  No product tripped a rule.", fg=typer.colors.GREEN)
    else:
        typer.secho(
            "  No decision rules configured yet; Actions sheet is empty by design.",
            fg=typer.colors.YELLOW,
        )
    if blocked:
        typer.secho(
            "  skipped: "
            + " · ".join(
                f"{count} {reason}" for reason, count in sorted(blocked.items())
            ),
            fg=typer.colors.YELLOW,
        )
    typer.echo(f"  {xlsx_path}")
    typer.echo(f"  {html_path}")

    if open_report:
        webbrowser.open(html_path.as_uri())


def _fetch(
    top: int, all_products: bool, raw_dir: Path
) -> tuple[list[dict], int, dict, str]:
    token = _login()
    try:
        with RestockClient(token) as client:
            filter_ = client.base_filter()
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / "model.json").write_text(
                json.dumps(client.fetch_model(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            if all_products:
                rows = client.fetch_all(filter_=filter_)
                total = len(rows)
            else:
                rows, total = client.fetch_top(top, filter_=filter_)
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise

    # Saved before anything parses it: replayable offline, and an audit trail
    # for a decision someone later disputes.
    (raw_dir / "rows.json").write_text(
        json.dumps({"total": total, "filter": filter_, "rows": rows}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return rows, total, filter_, "biz.pfa.com live pull"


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

    payload = {"total": total, "rows": batch[:rows]}
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        typer.echo(f"Wrote {out} ({total} rows available)")
    else:
        typer.echo(text)


if __name__ == "__main__":
    app()
