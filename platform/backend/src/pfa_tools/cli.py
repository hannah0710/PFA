"""`./pfa …` — the platform's command line.

    ./pfa web                         the site (frontend + API) on 127.0.0.1:8770
    ./pfa fulfillment fetch           log in, pull Vernon 2640, save the run
    ./pfa fulfillment replay A.json B.json   load a 10-08-style browser export as a run
    ./pfa fulfillment report          print the latest run's summary
    ./pfa fulfillment export          write the warehouse / sales Excel files
    ./pfa fulfillment probe           print one response per endpoint (field check)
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


if __name__ == "__main__":
    app()
