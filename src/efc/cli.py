"""efc command line."""

import typer

from efc import DISCLAIMER

app = typer.Typer(help=f"Efficient Frontier Capital. {DISCLAIMER}", no_args_is_help=True)
db_app = typer.Typer(no_args_is_help=True)
app.add_typer(db_app, name="db")


@db_app.command("init")
def db_init() -> None:
    """Create the DuckDB file and apply the schema."""
    from efc.db import connect

    con = connect()
    typer.echo(f"schema applied: {len(con.execute('show tables').fetchall())} tables")


@db_app.command("summary")
def db_summary() -> None:
    """Row counts and date ranges per table (never the data itself)."""
    from efc.db import connect, summary

    for table, info in summary(connect()).items():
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

    os.environ["EFC_LLM_PROVIDER"] = provider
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


@data_app.command("refresh")
def data_refresh(download: bool = typer.Option(True, help="Fetch new raw files first")) -> None:
    """Download raw files (optional) and rebuild all data tables from data/raw/."""
    from efc.config import get_settings
    from efc.data.load import refresh
    from efc.db import connect

    s = get_settings()
    out = refresh(connect(), s.path(s.raw_dir), download=download)
    for k, v in out.items():
        typer.echo(f"{k}: {v}")


live_app = typer.Typer(no_args_is_help=True)
app.add_typer(live_app, name="live")


@live_app.command("run-b")
def live_run_b(ts: str = typer.Option("", help="Decision time, ISO (default: now, IST)"),
               repo: str = typer.Option("", help="Local clone of the public track-record repo")):
    """Decide strategy B now (stale data -> no trade), write the snapshot and its hash."""
    from datetime import datetime
    from pathlib import Path

    from efc.db import connect
    from efc.live.calendar import now_ist
    from efc.live.jobs import weekly_b

    run_ts = datetime.fromisoformat(ts) if ts else now_ist()
    r = weekly_b(connect(), run_ts, track_repo=Path(repo) if repo else None)
    typer.echo(f"{r.status} {r.snapshot_path or ''}")


@live_app.command("settle")
def live_settle() -> None:
    """Fill pending orders whose next open is now in the database."""
    from efc.db import connect
    from efc.live.jobs import settle_pending

    typer.echo(f"trades: {settle_pending(connect())}")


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
def live_scheduler() -> None:
    """Run the APScheduler loop (used by the app container)."""
    from efc.live.scheduler import main

    main()
