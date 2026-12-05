"""efc command line."""

import typer

from efc import DISCLAIMER


def _open_db():
    """Connection for one command, holding the cross-process write lock until the process ends."""
    import atexit

    from efc.db import connect, write_lock

    lock = write_lock(wait_s=150)
    lock.__enter__()
    con = connect()
    atexit.register(lambda: (con.close(), lock.__exit__(None, None, None)))
    return con


app = typer.Typer(help=f"Efficient Frontier Capital. {DISCLAIMER}", no_args_is_help=True)
db_app = typer.Typer(no_args_is_help=True)
app.add_typer(db_app, name="db")


@db_app.command("init")
def db_init() -> None:
    """Create the DuckDB file and apply the schema."""

    con = _open_db()
    typer.echo(f"schema applied: {len(con.execute('show tables').fetchall())} tables")


@db_app.command("summary")
def db_summary() -> None:
    """Row counts and date ranges per table (never the data itself)."""
    from efc.db import summary

    for table, info in summary(_open_db()).items():
        rng = f"  {info['col']} {info['min']} .. {info['max']}" if "min" in info else ""
        typer.echo(f"{table:20s} {info['rows']:>10,d}{rng}")


llm_app = typer.Typer(no_args_is_help=True)
app.add_typer(llm_app, name="llm")


@llm_app.command("smoke")
def llm_smoke(provider: str = typer.Option(..., help="ollama | claude_sdk | claude_api")) -> None:
    """Ask one provider 2+3 and validate the JSON answer (cache bypassed)."""
    import os

    from pydantic import BaseModel

    from efc.llm import LLMUnavailable, generate

    class SmokeAnswer(BaseModel):
        answer: int

    from efc.llm import gateway

    os.environ["EFC_LLM_PROVIDER"] = provider
    if not gateway.has_connection():
        gateway.configure(con=_open_db())
    try:
        out = generate("triage", "You are a calculator. Answer in JSON.",
                       [{"role": "user", "content": "What is 2+3? Put the number in 'answer'."}],
                       schema=SmokeAnswer, use_cache=False)
    except LLMUnavailable as e:
        typer.echo(f"{provider}: UNAVAILABLE ({e.reason}) {e}")
        raise typer.Exit(1) from e
    typer.echo(f"{provider}: answer={out.answer}")


data_app = typer.Typer(no_args_is_help=True)
app.add_typer(data_app, name="data")


@data_app.command("review")
def data_review(symbol: str, month: str = typer.Argument(..., help="YYYY-MM")) -> None:
    """Confirm that a flagged big move is genuine, so the month and the stock can be used."""
    import pandas as pd

    con, me = _open_db(), (pd.Timestamp(f"{month}-01") + pd.offsets.MonthEnd(0)).date()
    n = con.execute("select count(*) from data_flags where symbol = ? and month_end = ?",
                    [symbol, me]).fetchall()[0][0]
    if n:
        con.execute("update data_flags set reviewed = true where symbol = ? and month_end = ?",
                    [symbol, me])
    else:
        con.execute("insert into data_flags values (?, ?, 'manual_review', NULL, true, now())",
                    [me, symbol])
    typer.echo(f"{symbol} {me}: marked as reviewed")


@data_app.command("refresh")
def data_refresh(download: bool = typer.Option(True, help="Fetch new raw files first")) -> None:
    """Download raw files (optional) and rebuild all data tables from data/raw/."""
    from efc.config import get_settings
    from efc.data.load import refresh

    s = get_settings()
    out = refresh(_open_db(), s.path(s.raw_dir), download=download)
    for k, v in out.items():
        typer.echo(f"{k}: {v}")


live_app = typer.Typer(no_args_is_help=True)
app.add_typer(live_app, name="live")


@live_app.command("run-b")
def live_run_b(
    repo: str = typer.Option("", help="Local clone of the public track-record repo"),
) -> None:
    """Decide strategy B now (stale data -> no trade), write the snapshot and its hash."""
    from pathlib import Path

    from efc.cio.cycle import run_cycle
    from efc.config import get_settings
    from efc.live.calendar import now_ist

    start = get_settings().live_start
    if now_ist() < start:
        typer.echo(f"book B goes live on {start:%d %b %Y %H:%M} IST; nothing recorded")
        raise typer.Exit(1)
    con = _open_db()  # may wait for another job; the cycle reads the clock after that
    r = run_cycle(con, now_ist().date(), ("B",), track_repo=Path(repo) if repo else None)
    typer.echo(f"{r.per_book_status['B']} {r.snapshots.get('B', '')}")


@live_app.command("settle")
def live_settle() -> None:
    """Fill pending orders whose next open is now in the database."""
    from efc.live.jobs import settle_pending

    typer.echo(f"trades: {settle_pending(_open_db())}")


@live_app.command("push-hash")
def live_push_hash(path: str, repo: str) -> None:
    """Commit a snapshot's SHA-256 (never the snapshot) to the track-record repo and push."""
    from pathlib import Path

    from efc.live.hashlog import commit_hash

    typer.echo(commit_hash(Path(path), Path(repo)))


@live_app.command("push-pending")
def live_push_pending(repo: str) -> None:
    """Publish every unpublished snapshot hash to the track-record repo (run on the host)."""
    from pathlib import Path

    from efc.config import get_settings
    from efc.live.hashlog import push_pending

    s = get_settings()
    for line in push_pending(s.path(s.live_dir) / "snapshots", Path(repo)):
        typer.echo(line)


@live_app.command("scheduler")
def live_scheduler(role: str = typer.Option("core", help="core | desks")) -> None:
    """Run the scheduler loop (used by the containers)."""
    from efc.live.scheduler import main

    main(role)


@live_app.command("rehearse")
def live_rehearse(ai: bool = typer.Option(True, help="Run the AI desks too")) -> None:
    """One full cycle for every book on a copy of the database. Touches nothing live."""
    from efc.cio.rehearsal import rehearse

    typer.echo(rehearse(ai))


@data_app.command("past-members")
def data_past_members() -> None:
    """Fetch prices of companies that have left the Nifty 100 (once, for backtests)."""
    from efc.config import get_settings
    from efc.data.load import PRICE_START
    from efc.data.past_members import download_past

    s = get_settings()
    for k, v in download_past(_open_db(), s.path(s.raw_dir), PRICE_START).items():
        typer.echo(f"{k}: {len(v)} {', '.join(v)}")


@data_app.command("fundamentals")
def data_fundamentals(symbols: list[str]) -> None:
    """Load company exports from data/raw/fundamentals/ (any file name)."""
    from efc.config import get_settings
    from efc.research.fundamentals import CsvExportSource, ingest

    s = get_settings()
    con = _open_db()
    names = dict(con.execute("select symbol, company from universe").fetchall())
    src = CsvExportSource(s.path(s.raw_dir) / "fundamentals", names)
    for sym, n in ingest(con, src, symbols).items():
        typer.echo(f"{sym}: {n} rows")


research_app = typer.Typer(no_args_is_help=True)
app.add_typer(research_app, name="research")


@research_app.command("model")
def research_model(symbol: str) -> None:
    """Build research/private/<SYMBOL>/model.xlsx from assumptions.yaml (created if missing)."""
    from efc.research.model_builder import build_company_model, load_assumptions

    con = _open_db()
    typer.echo(str(build_company_model(con, symbol, load_assumptions(con, symbol))))


report_app = typer.Typer(no_args_is_help=True)
app.add_typer(report_app, name="report")


@report_app.command("draft")
def report_draft(kind: str, symbol: str) -> None:
    """Draft initiation | memo | preview | review for a covered company."""
    from efc.llm import gateway
    from efc.research.reports import BLOCKS, draft_report

    if kind not in BLOCKS:
        raise typer.BadParameter(f"kind must be one of {', '.join(BLOCKS)}")
    con = _open_db()
    gateway.configure(con=con)
    typer.echo(str(draft_report(con, kind, symbol)))


@report_app.command("pack")
def report_pack(month: str) -> None:
    """The committee's workbook for a month (YYYYMM), with the textbook charts."""
    from efc.interfaces import store
    from efc.interfaces.excel_pack import excel_pack

    con = store.open_read_only(store.source(refresh=True)[0])
    typer.echo(str(excel_pack(con, month)))


@report_app.command("signoff")
def report_signoff(path: str, by: str = typer.Option("Sudhanshu")) -> None:
    """Mark a finished draft as signed off. It can't be regenerated after that."""
    from pathlib import Path

    from efc.research.reports import signoff

    signoff(Path(path), by)
    typer.echo(f"signed off by {by}")


view_app = typer.Typer(no_args_is_help=True)
app.add_typer(view_app, name="view")


@view_app.command("add")
def view_add(file: str = typer.Option(..., help="YAML file with the view")) -> None:
    """Enter one of your own views. Its timestamp is locked to now."""
    from pathlib import Path

    from efc.views.store import add_human_view

    typer.echo(add_human_view(_open_db(), Path(file)))


@research_app.command("check")
def research_check() -> None:
    """Check every thesis: kill criteria, KPI misses and catalysts due within a week."""
    from datetime import date

    from efc.research.thesis import run_thesis_checks

    for a in run_thesis_checks(_open_db(), date.today()):
        typer.echo(f"{a.symbol} {a.kind}: {a.detail}")


backtest_app = typer.Typer(no_args_is_help=True)
app.add_typer(backtest_app, name="backtest")


@backtest_app.command("ablation")
def backtest_ablation() -> None:
    """Compare index, theory and momentum, and rewrite the tables in backtests/."""
    from efc.backtest.ablation import run_all
    from efc.config import get_settings

    s = get_settings()
    for p in run_all(s.path(s.db_path)):
        typer.echo(p)


@app.command("app")
def run_app(port: int = 8501, browser: bool = True, showcase: bool = False) -> None:
    """Open the fund's app in the browser (this PC only). --showcase hides names and recent data."""
    import os
    import subprocess
    import sys
    import threading
    import webbrowser

    from efc.config import ROOT
    from efc.interfaces import store

    if showcase:
        os.environ["EFC_SHOWCASE"] = "1"
    home = str(store.HOME)
    opts = ["--server.address", "localhost", "--server.port", str(port)]
    opts += ["--server.headless", "true"]  # skips Streamlit's own prompts
    typer.echo(f"The app is at http://localhost:{port}. Press Ctrl+C to stop it.")
    if browser:
        threading.Timer(4, webbrowser.open, [f"http://localhost:{port}"]).start()
    subprocess.run([sys.executable, "-m", "streamlit", "run", home, *opts], cwd=ROOT, check=False)


@app.command("mcp")
def run_mcp(showcase: bool = False) -> None:
    """Serve the read-only questions to Claude over stdio (see README). --showcase: codes, 3 months
    late, as in the app's showcase version."""
    import os

    from efc.interfaces.mcp_server import main

    if showcase:
        os.environ["EFC_SHOWCASE"] = "1"

    main()


letter_app = typer.Typer(no_args_is_help=True)
app.add_typer(letter_app, name="letter")


@letter_app.command("draft")
def letter_draft(month: str, force: bool = False) -> None:
    """Draft the letter for a month (YYYYMM) in drafts/. --force replaces an existing draft."""
    from efc.interfaces.letter import draft_letter
    from efc.llm import gateway

    con = _open_db()
    gateway.configure(con=con)
    typer.echo(str(draft_letter(con, month, force=force)))


@letter_app.command("approve")
def letter_approve(month: str, by: str = typer.Option("Sudhanshu")) -> None:
    """Move an edited draft to reports/letters/ and record the approval."""
    from efc.interfaces.letter import approve_letter

    typer.echo(str(approve_letter(_open_db(), month, by)))


showcase_app = typer.Typer(no_args_is_help=True)
app.add_typer(showcase_app, name="showcase")


@showcase_app.callback()
def _showcase() -> None:
    """Material that can be shown to others."""


@showcase_app.command("export")
def showcase_export() -> None:
    """Write masked, delayed charts to exports/linkedin/."""
    from efc.interfaces import showcase

    for p in showcase.export(paths=showcase.saved_paths()):
        typer.echo(p)


eval_app = typer.Typer(no_args_is_help=True)
app.add_typer(eval_app, name="eval")


@eval_app.command("events")
def eval_events(provider: str = typer.Option(...), limit: int = typer.Option(0)) -> None:
    """Score a provider's event labels against tests/eval/events.jsonl."""
    import json
    import os
    import time

    from efc.config import ROOT
    from efc.desks.events import label_text, score_eval
    from efc.llm import gateway

    os.environ["EFC_LLM_PROVIDER"] = provider
    gateway.configure(con=_open_db())
    text = (ROOT / "tests" / "eval" / "events.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(x) for x in text.splitlines()]
    t0 = time.perf_counter()
    out = score_eval(rows[: limit or None], label_text)
    out["seconds_per_item"] = round((time.perf_counter() - t0) / out["n"], 1)
    typer.echo(json.dumps(out))
