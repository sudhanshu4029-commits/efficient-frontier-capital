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
