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
