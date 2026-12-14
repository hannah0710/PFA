"""`./pfa …` — the platform's command line.

    ./pfa web                         the site (frontend + API) on 127.0.0.1:8770
    ./pfa fulfillment fetch           log in, pull Vernon 2640, save the run
    ./pfa fulfillment replay A.json B.json   load a 10-08-style browser export as a run
    ./pfa fulfillment report          print the latest run's summary
    ./pfa fulfillment export          write the warehouse / sales Excel files
    ./pfa fulfillment probe           print one response per endpoint (field check)
    ./pfa transit pull                log in, pull every overseas container, save the run
    ./pfa transit show                print the latest run's summary
    ./pfa transit probe               print one response per transport endpoint
    ./pfa pfacom pull                 log in, pull PFA.com's sales orders, save the run
    ./pfa pfacom show                 print the latest run's summary (since the launch date)
    ./pfa temu sync                   read the Temu Google Sheet (SKUs + listings)
    ./pfa temu pull                   sheet, then log in to my168: stock + Temu orders
    ./pfa temu show                   print the latest pull's suggestions
    ./pfa temu batch FILE             load a TEMU order export for shipping, print its labels
    ./pfa temu my168-products         compare the listings with my168's products
    ./pfa restock run                 log in, pull the restock report, write Excel + HTML
    ./pfa restock run --replay DIR    recompute a saved day's raw/ folder
"""

import json
import webbrowser
from pathlib import Path
from typing import Optional

import httpx
import typer

from pfa_tools.core.config import APP_NAME, PORT

app = typer.Typer(no_args_is_help=True, add_completion=False)
fulfillment = typer.Typer(no_args_is_help=True, help="仓库订单履约建议")
app.add_typer(fulfillment, name="fulfillment")
transit = typer.Typer(no_args_is_help=True, help="海运在途柜监控")
app.add_typer(transit, name="transit")
pfacom = typer.Typer(no_args_is_help=True, help="PFA.com 订单看板")
app.add_typer(pfacom, name="pfacom")
temu = typer.Typer(no_args_is_help=True, help="Temu 管理（库存 / listing）")
app.add_typer(temu, name="temu")


def _restock_cli():
    from pfa_tools.tools.restock.cli import app as restock_app

    return restock_app


app.add_typer(_restock_cli(), name="restock", help="补货建议（run / dump-schema / dump-products / dump-orders）")

DEFAULT_WAREHOUSE = "Vernon 2640"


def _port_owner(port: int) -> Optional[str]:
    """None if free, "pfa" if this platform answers there, "other" otherwise."""
    import socket

    with socket.socket() as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", port)) != 0:
            return None
    try:
        body = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2.0).json()
    except (httpx.HTTPError, ValueError):
        return "other"
    return "pfa" if body.get("app") == APP_NAME else "other"


@app.command()
def web(
    port: int = typer.Option(PORT, help="Port to listen on."),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the site in the browser."),
    reload: bool = typer.Option(False, help="Restart on code changes (development)."),
) -> None:
    """Run the site: the built frontend and every tool's API."""
    import uvicorn

    url = f"http://127.0.0.1:{port}"
    owner = _port_owner(port)
    if owner == "pfa":
        typer.echo(f"{APP_NAME} is already running at {url}")
        if open_browser:
            webbrowser.open(url)
        return
    if owner == "other":
        typer.echo(f"Port {port} is taken by another program. Try: ./pfa web --port {port + 1}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{APP_NAME}: {url}  (Ctrl+C to stop)")
    if open_browser:
        import threading

        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(
        "pfa_tools.api.main:create_app", factory=True, host="127.0.0.1", port=port,
        log_level="warning", reload=reload,
    )


@fulfillment.command()
def fetch(warehouse: str = typer.Option(DEFAULT_WAREHOUSE, help="Warehouse name.")) -> None:
    """Log in (a Chrome window opens), pull the warehouse, save the run."""
    from pfa_tools.core.jobs import Job
    from pfa_tools.tools.fulfillment import service

    job = Job(id="cli", tool="fulfillment", label=warehouse)
    last = [""]

    def progress(stage: str, done: int = 0, total: int = 0) -> None:
        text = f"{stage} {done}/{total}" if total else stage
        if text != last[0] and (not total or done == total or done % 25 == 0):
            typer.echo(text)
            last[0] = text

    job.progress = progress  # type: ignore[method-assign]
    run_id = service.pull(warehouse, job)
    typer.echo(f"saved: {run_id}")
    _summary(run_id)


@fulfillment.command()
def replay(
    orderfirst: Path = typer.Argument(..., exists=True, help="mt_ca_orderfirst_<date>.json"),
    eta: Optional[Path] = typer.Argument(None, exists=True, help="mt_ca_c_eta2_<date>.json"),
) -> None:
    """Save a browser-script export (10-08 format) as a run."""
    from pfa_tools.tools.fulfillment import runs
    from pfa_tools.tools.fulfillment.sources import legacy

    run_id = runs.save(legacy.load(orderfirst, eta))
    typer.echo(f"saved: {run_id}")
    _summary(run_id)


@fulfillment.command()
def report(run: Optional[str] = typer.Option(None, help="Run id; the latest when left out.")) -> None:
    """Print a run's summary."""
    from pfa_tools.tools.fulfillment import runs

    run_id = run or runs.latest()
    if not run_id:
        typer.echo("No runs yet.", err=True)
        raise typer.Exit(1)
    _summary(run_id)


@fulfillment.command()
def export(
    out_dir: Path = typer.Option(Path("."), help="Folder to write the two files to."),
    run: Optional[str] = typer.Option(None, help="Run id; the latest when left out."),
) -> None:
    """Write the warehouse and sales Excel files."""
    from pfa_tools.tools.fulfillment import export as export_mod
    from pfa_tools.tools.fulfillment import runs, service

    run_id = run or runs.latest()
    if not run_id:
        typer.echo("No runs yet.", err=True)
        raise typer.Exit(1)
    result = service.result(run_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{result['run']['warehouse']}_履约建议_{result['run']['as_of']}"
    (out_dir / f"{stem}_仓库版.xlsx").write_bytes(export_mod.warehouse_workbook(result))
    (out_dir / f"{stem}_销售版.xlsx").write_bytes(export_mod.sales_workbook(result))
    typer.echo(f"wrote {out_dir / stem}_仓库版.xlsx and _销售版.xlsx")


@fulfillment.command()
def probe(
    warehouse: str = typer.Option(DEFAULT_WAREHOUSE),
    out: Optional[Path] = typer.Option(None, help="Write the JSON here instead of printing it."),
) -> None:
    """Log in and print one sample response from each endpoint."""
    from pfa_tools.integrations.pfa.auth import tokens
    from pfa_tools.integrations.pfa.client import PfaClient
    from pfa_tools.tools.fulfillment.sources import live

    with PfaClient(tokens.get()) as client:
        sample = live.probe(client, warehouse)
    text = json.dumps(sample, ensure_ascii=False, indent=2)
    if out:
        out.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {out}")
    else:
        typer.echo(text)


def _summary(run_id: str) -> None:
    from pfa_tools.tools.fulfillment import service

    r = service.result(run_id)
    s = r["summary"]
    typer.echo(
        f"{r['run']['warehouse']} {r['run']['pulled_at'][:16]}  {s['orders']} orders "
        f"(window {r['window_days']}d, excluded {s['excluded'] or 0})\n"
        f"  A {s['A']}  B {s['B']}  C {s['C']}  —  C ready after pickup {s['ready']}, "
        f"partial {s['partial']}, waiting {s['waiting']}\n"
        f"  containers to pick up: {s['containers']} (arrived: {r['arrived']['mode']}, {r['arrived']['count']})\n"
        f"  past cancel date: {', '.join(s['past_cancel']) or '—'}   abnormal in-transit locks: {s['stale_locks']}"
    )


@transit.command("pull")
def transit_pull() -> None:
    """Log in, pull every overseas container, save the run."""
    from pfa_tools.tools.transit import service

    def progress(stage: str, done: int = 0, total: int = 0) -> None:
        typer.echo(f"  {stage} {done}/{total}" if total else f"  {stage}")

    run_id = service.pull(progress)
    typer.echo(f"saved {run_id}")
    _transit_summary(run_id)


@transit.command("show")
def transit_show(run: Optional[str] = typer.Option(None, help="Run id; the latest when left out.")) -> None:
    """Print a saved run's summary."""
    from pfa_tools.tools.transit import runs

    run_id = run or runs.latest()
    if not run_id:
        raise typer.Exit("还没有拉过数据：先运行 ./pfa transit pull")
    _transit_summary(run_id)


def _transit_summary(run_id: str) -> None:
    from pfa_tools.tools.transit import service

    r = service.result(run_id)
    s = r["summary"]
    typer.echo(
        f"{r['run']['pulled_at'].isoformat()[:16]}  海上 {s['on_water']} 柜 · 收货中 {s['receiving']} · "
        f"7 天内到 {s['arriving_soon']} · 陈旧记录 {s['stale']}"
    )
    for w in s["by_warehouse"]:
        typer.echo(f"  {w['warehouse']:<14} 海上 {w['on_water']:>3}  收货中 {w['receiving']:>2}  7 天内到 {w['arriving_soon']:>2}")
    typer.echo("  异常：" + "  ".join(f"{r['groups'][g]} {n}" for g, n in s["issues"].items()))
    if s["pressure_days"]:
        typer.echo(f"  未来 14 天有 {s['pressure_days']} 天卸不完，最早 {s['first_pressure_day']}")
    for m in r["moves"]:
        old = sum(1 for o in m["orders"] if o["side"] == "from")
        typer.echo(
            f"  改仓 {m['at'].astimezone():%m/%d %H:%M} {m['container'] or m['key']}: "
            f"{m['from_warehouse'] or '原仓未知'} → {m['to_warehouse'] or m['warehouse_now']}"
            f"（{m['status_name']}，锁在柜上的订单 {len(m['orders'])} 行，原仓 {old} 行）"
        )
    for w in r["run"]["warnings"]:
        typer.echo(f"  ! {w}")


@transit.command("probe")
def transit_probe(
    out: Optional[Path] = typer.Option(None, help="Write the JSON here instead of printing it."),
) -> None:
    """Log in and print one sample response from each transport endpoint."""
    from pfa_tools.integrations.pfa.auth import tokens
    from pfa_tools.integrations.pfa.client import PfaClient
    from pfa_tools.tools.transit.sources import live

    with PfaClient(tokens.get()) as client:
        sample = live.probe(client)
    text = json.dumps(sample, ensure_ascii=False, indent=2)
    if out:
        out.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {out}")
    else:
        typer.echo(text)


@pfacom.command("pull")
def pfacom_pull() -> None:
    """Log in, pull PFA.com's sales orders, save the run."""
    from pfa_tools.tools.pfacom import service

    def progress(stage: str, done: int = 0, total: int = 0) -> None:
        typer.echo(f"  {stage} {done}/{total}" if total else f"  {stage}")

    run_id = service.pull(progress)
    typer.echo(f"saved {run_id}")
    _pfacom_summary(run_id)


@pfacom.command("show")
def pfacom_show(run: Optional[str] = typer.Option(None, help="Run id; the latest when left out.")) -> None:
    """Print a saved run's summary, from the launch date to today."""
    from pfa_tools.tools.pfacom import runs

    run_id = run or runs.latest()
    if not run_id:
        raise typer.Exit("还没有拉过数据：先运行 ./pfa pfacom pull")
    _pfacom_summary(run_id)


def _pfacom_summary(run_id: str) -> None:
    from pfa_tools.tools.pfacom import service

    r = service.result(run_id)
    s, g, c, f = r["summary"], r["range"], r["customers"], r["fulfillment"]
    pct = lambda v: "—" if v is None else f"{v:.0%}"  # noqa: E731
    typer.echo(
        f"{g['start']} – {g['end']}  订单 {s['orders']}（每天 {s['per_day']}）· 客户自助 {pct(s['self_share'])} · "
        f"完成率 {pct(s['completion_rate'])} · 完成金额 ${s['done']['amount']:,.0f}"
    )
    for key, label in r["channels"].items():
        x = s["by_channel"][key]
        typer.echo(
            f"  {label:<8} {x['orders']:>4} 单  完成 {x['completed']:>3}  取消 {x['canceled']:>3}  进行中 {x['open']:>3}  "
            f"完成率 {pct(x['completion_rate'])}"
        )
    typer.echo(
        f"  客户 {c['active']}（新 {c['new']}）· 复购客户占比 {pct(c['repeat_share'])} · "
        f"{c['window_days']} 天复购率 {pct(c['repurchase_rate'])}（{c['repurchased']}/{c['cohort']}）"
    )
    typer.echo(
        f"  发货用时中位 {f['median']} 天 · P90 {f['p90']} 天 · {f['target_days']} 天内 {pct(f['on_target'])} · "
        f"积压 {len(r['backlog'])} 单 · 待付款 {len(r['unpaid'])} 单"
    )
    excluded = r["excluded"]
    if excluded["tests"] or excluded["customers"]:
        typer.echo(f"  未计入：测试单 {excluded['tests']}，排除客户 {excluded['customers']}")
    for w in r["run"]["warnings"]:
        typer.echo(f"  ! {w}")


@temu.command("sync")
def temu_sync() -> None:
    """Read the Google Sheet; what people entered on the listings page stays."""
    from pfa_tools.tools.temu_management import service

    out = service.sync_sheet()
    typer.echo(f"products {out['products']} · listings {out['listings']} (new {out['added']}, gone {out['removed']})")
    for w in out["warnings"]:
        typer.echo(f"  ! {w}")


@temu.command("pull")
def temu_pull() -> None:
    """Read the sheet, log in to my168, pull stock and Temu orders, save them."""
    from pfa_tools.tools.temu_management import service

    def progress(stage: str, done: int = 0, total: int = 0) -> None:
        typer.echo(f"  {stage} {done}/{total}" if total else f"  {stage}")

    out = service.pull(progress)
    typer.echo(f"saved pull {out['pull']}: {out['stock_rows']} stock rows, {out['orders']} orders "
               f"({out['details_read']} read in detail), {out['requests']} requests")
    temu_show()


@temu.command("show")
def temu_show() -> None:
    """Print the latest pull's suggestions."""
    from pfa_tools.tools.temu_management import service

    r = service.result()
    if not r["pull"]:
        raise typer.Exit("还没有拉过数据：先运行 ./pfa temu pull")
    typer.echo(f"pull {r['pull']['id']} at {r['pull']['pulled_at']} · {r['counts']}")
    for row in r["skus"]:
        for a in row["actions"]:
            typer.echo(f"  {row['sku']:<14} {a['text']}")
    for w in r["pull"]["warnings"]:
        typer.echo(f"  ! {w}")


@temu.command("batch")
def temu_batch(path: Path) -> None:
    """Load a TEMU order export as a shipping batch and print each label."""
    from pfa_tools.tools.temu_management.shipping import service

    batch = service.create_batch(path.read_bytes(), path.name)
    typer.echo(f"batch {batch.id}: {len(batch.orders)} orders")
    for o in batch.orders:
        lines = ", ".join(f"{l.sku_id}×{l.quantity}" for l in o.lines)
        p = o.package
        size = p.problem or f"{p.length_in}×{p.width_in}×{p.height_in} in, {p.weight_oz} oz"
        typer.echo(f"  {o.order_id}  {o.state:3}  {lines}  {size}")


@temu.command("my168-products")
def temu_my168_products() -> None:
    """Compare the listings that have a Temu SKU ID with my168's products."""
    from pfa_tools.tools.temu_management.shipping import service

    out = service.check_products()
    counts: dict[str, int] = {}
    for r in out["rows"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        if r["status"] != "exists":
            typer.echo(f"  {r['status']:9} {r['sku_id']}  {r['item_no']}  {r['problem']}")
    typer.echo(counts)


if __name__ == "__main__":
    app()
