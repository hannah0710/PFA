"""Command line entry point."""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
import typer

from price_watch import config, store
from price_watch.auth import LoginAborted, get_token
from price_watch.diff import Diff, diff_runs, normalize, recently_updated
from price_watch.report import TIER, write_report
from price_watch.sources import PfaApiError, PortalSource
from price_watch.store import Run, SkuPrice

app = typer.Typer(add_completion=False, help="PFA tier-price archive + change list")

# Resolving who changed a price costs one request per SKU, so a mass repricing
# doesn't turn into thousands of calls; the rest are simply left without a name.
_MAX_OPERATOR_LOOKUPS = 150


def _fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def _report_path(run: Run) -> Path:
    stamp = run.pulled_at[:16].replace(":", "").replace(" ", "-")
    return config.OUT_DIR / run.pulled_at[:10] / f"price-changes-{stamp}.xlsx"


def _summarize(diff: Diff) -> None:
    if diff.is_empty:
        typer.secho("无变动。", fg=typer.colors.GREEN)
        return
    up = sum(1 for c in diff.changed if (c.delta or 0) > 0)
    typer.echo(
        f"{TIER}价变动 {len(diff.changed)} 个（涨 {up} / 降 {len(diff.changed) - up}），"
        f"新设 {len(diff.newly_set)}，清空 {len(diff.cleared)}，"
        f"新增 SKU {len(diff.added)}，下架 SKU {len(diff.removed)}"
    )
    for change in diff.changed[:15]:
        typer.echo(
            f"  {change.sku.sku:<12} {change.old} → {change.new}  ({change.pct:+.1%})"
        )
    if len(diff.changed) > 15:
        typer.echo(f"  … 其余 {len(diff.changed) - 15} 个见 Excel")


def _resolve_operators(
    conn: sqlite3.Connection, source: PortalSource, items: list[SkuPrice]
) -> None:
    """Best effort: fill the operators table for the people behind `items`."""
    known = store.operator_names(conn)
    lookups = 0
    for item in items:
        if not item.operator_id or item.operator_id in known or not item.product_id:
            continue
        if lookups >= _MAX_OPERATOR_LOOKUPS:
            break
        lookups += 1
        try:
            names = source.operator_names(item.product_id)
        except (PfaApiError, httpx.HTTPError):
            continue
        known.update(names)
        store.save_operators(conn, names)


@app.command()
def run(
    open_report: bool = typer.Option(True, "--open/--no-open", help="Open the Excel when done."),
) -> None:
    """Log in, pull every enabled product, archive it, list what changed."""
    try:
        token = get_token()
    except LoginAborted as exc:
        _fail(str(exc))

    conn = store.connect()
    now = datetime.now().astimezone()
    pulled_at = now.strftime("%Y-%m-%d %H:%M:%S")

    with PortalSource(token) as source:
        try:
            snapshot = source.fetch(
                progress=lambda done, total: typer.echo(f"  pulled {done}/{total}")
            )
        except PfaApiError as exc:
            _fail(
                "Session expired — run the command again and log in."
                if exc.is_auth_error
                else f"The API rejected the request — {exc}"
            )
        except httpx.HTTPError as exc:
            _fail(f"Couldn't reach biz.pfa.com ({exc.__class__.__name__}: {exc}).")

        if not snapshot.products:
            _fail("The pull came back empty — nothing archived.")
        if snapshot.duplicate_skus:
            typer.secho(
                f"Warning: {len(snapshot.duplicate_skus)} duplicate SKU rows ignored "
                f"(e.g. {', '.join(snapshot.duplicate_skus[:5])}).",
                fg=typer.colors.YELLOW,
            )

        run_id = store.save_snapshot(conn, snapshot, pulled_at)
        store.save_raw(snapshot, pulled_at)
        new_run = store.get_run(conn, run_id)
        old_run = store.previous_run(conn, run_id)
        new = store.load_watched(conn, run_id)
        priced = sum(1 for item in new.values() if normalize(item.price) is not None)
        typer.echo(
            f"Archived run #{run_id}: {len(new)} products, {priced} with a {TIER} price."
        )

        if old_run is None:
            diff, recent = None, recently_updated(new, now, config.BASELINE_RECENT_DAYS)
            _resolve_operators(conn, source, recent)
            typer.echo(
                f"第一次留档，已建立基线。近 {config.BASELINE_RECENT_DAYS} 天改过{TIER}价的 "
                f"SKU 有 {len(recent)} 个（仅供参考，无旧价）。"
            )
        else:
            diff, recent = diff_runs(store.load_watched(conn, old_run.run_id), new), None
            _resolve_operators(
                conn, source, [c.sku for c in diff.changed + diff.newly_set + diff.cleared]
            )
            typer.echo(f"对比基准：run #{old_run.run_id}（{old_run.pulled_at}）")
            _summarize(diff)

    path = write_report(
        _report_path(new_run), new_run, old_run, diff, store.operator_names(conn), recent
    )
    typer.echo(f"Report: {path}")
    if open_report:
        typer.launch(str(path))


@app.command()
def diff(
    from_: str = typer.Option(..., "--from", help="Older run: id or date (YYYY-MM-DD)."),
    to: Optional[str] = typer.Option(None, "--to", help="Newer run; defaults to the latest."),
    open_report: bool = typer.Option(True, "--open/--no-open"),
) -> None:
    """Compare two archived runs. No login needed."""
    conn = store.connect()
    runs = store.list_runs(conn)
    if not runs:
        _fail("No runs archived yet — do `./pricewatch run` first.")

    old_run = store.resolve_run(conn, from_)
    new_run = store.resolve_run(conn, to) if to else runs[-1]
    if old_run is None or new_run is None:
        _fail("No run matches that id/date. See `./pricewatch runs`.")
    if old_run.run_id >= new_run.run_id:
        _fail("--from must be an earlier run than --to.")

    result = diff_runs(
        store.load_watched(conn, old_run.run_id), store.load_watched(conn, new_run.run_id)
    )
    typer.echo(f"run #{old_run.run_id}（{old_run.pulled_at}） → run #{new_run.run_id}（{new_run.pulled_at}）")
    _summarize(result)

    path = config.OUT_DIR / "diff" / f"price-changes-run{old_run.run_id}-to-run{new_run.run_id}.xlsx"
    write_report(path, new_run, old_run, result, store.operator_names(conn))
    typer.echo(f"Report: {path}")
    if open_report:
        typer.launch(str(path))


@app.command()
def history(sku: str) -> None:
    """One SKU's archived prices across runs, all three tiers."""
    conn = store.connect()
    rows = store.sku_history(conn, sku)
    if not rows:
        _fail(f"No archived prices for SKU {sku}.")

    typer.echo(f"{'run':>4}  {'pulled':<16}  {'tier':<4}  {'case':>8}  {'inner':>8}  {'piece':>8}  {'MSRP':>8}  edited")
    for row in rows:
        typer.echo(
            f"{row['run_id']:>4}  {row['pulled_at'][:16]:<16}  "
            f"{config.TIER_NAMES.get(row['tier'], row['tier']):<4}  "
            f"{row['case_price'] or 0:>8.2f}  {row['inner_pack_price'] or 0:>8.2f}  "
            f"{row['piece_price'] or 0:>8.2f}  {row['suggest_retail_price'] or 0:>8.2f}  "
            f"{(row['update_time'] or '')[:16]}"
        )


@app.command()
def runs() -> None:
    """List the archived snapshots."""
    conn = store.connect()
    archived = store.list_runs(conn)
    if not archived:
        typer.echo("No runs archived yet.")
        return
    for item in archived:
        typer.echo(f"#{item.run_id:<4} {item.pulled_at}  {item.product_count} products  ({item.source})")


if __name__ == "__main__":
    app()
