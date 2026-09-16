"""Command line entry point."""

import json
import webbrowser
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Optional

import httpx
import typer

from restock_advisor import config
from restock_advisor.auth import LoginAborted, get_token
from restock_advisor.client import PfaApiError, RestockClient
from restock_advisor.rank import active_count, top_n
from restock_advisor.report.html import write_html
from restock_advisor.report.workbook import build_manifest, write_workbook
from restock_advisor.rules import engine
from restock_advisor.rules import lock_cover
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
    else:
        rows, total, filter_, source, raw_arrivals = _gather(top, all_products, raw_dir)

    if not rows:
        _fail("No rows came back — nothing to report.")

    products = wash_rows(rows)
    ranked = top_n(products, top)
    warehouses = warehouse_names(products)

    arrivals = _parse_arrivals(raw_arrivals)
    all_decisions = engine.run(ranked, warehouses, expected_arrivals=arrivals)
    # Shortfalls with nothing locked at that warehouse can't be transferred, so
    # they're left out of the output; the count keeps a short action list from
    # reading as "little to do".
    # Kept per rule: "nothing locked" means different things to a rule that
    # moves locked stock and one that creates locks.
    skipped = {
        "replenish": blocked_summary(ranked, warehouses),
        "lock": lock_cover.blocked_summary(ranked, warehouses, arrivals),
    }

    # Urgency tiers, layered on top of the same R1/R2 assessments the engine
    # just ran — see rules/priority.py for what PX means and why it isn't
    # "more urgent than P0".
    priorities = assess_priorities(ranked, warehouses, expected_arrivals=arrivals)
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

    action_tiers = decision_tier_counts(decisions, priority_index)
    attention_tiers = attention_tier_counts(priorities)

    manifest = build_manifest(
        products=ranked,
        warehouses=warehouses,
        total_available=total,
        active=active_count(ranked),
        top_n=top if top is not None else "all (no limit)",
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
    )

    xlsx_path = write_workbook(
        run_dir / "decisions.xlsx", ranked, warehouses, decisions, manifest, priorities
    )
    html_path = write_html(
        run_dir / "report.html",
        ranked,
        decisions,
        source=source,
        total_available=total,
        active=active_count(ranked),
        priorities=priorities,
    )

    active = active_count(ranked)
    scope = f"top {top}" if top is not None else "every matching product"
    typer.echo(f"\n{len(ranked)} products ({scope}) · {active} sold in the last 7 days")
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


def _gather(
    top: Optional[int], all_products: bool, raw_dir: Path
) -> tuple[list[dict], int, dict, str, dict]:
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
                rows, total = client.fetch_top(top, filter_=filter_)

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
    except PfaApiError as exc:
        _fail(_auth_message(exc))
        raise
    except httpx.HTTPError as exc:
        _fail(_network_message(exc))
        raise

    return rows, total, filter_, "biz.pfa.com live pull", arrivals


def _fetch_arrivals(
    client: RestockClient, rows: list[dict], top: Optional[int], raw_dir: Path
) -> dict:
    """Delivery dates for the products that might lock expected stock.

    Only products short of cover at a warehouse holding expected stock — tens of
    calls, not hundreds. Saved beside the rows so `--replay` reproduces the same
    decisions.
    """
    ranked = top_n(wash_rows(rows), top)
    warehouses = warehouse_names(ranked)
    candidates = lock_cover.arrival_lookup_candidates(ranked, warehouses)
    if not candidates:
        return {}

    by_id = {p.product_id: p for p in ranked}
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


if __name__ == "__main__":
    app()
