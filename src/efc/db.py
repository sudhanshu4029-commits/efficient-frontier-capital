"""DuckDB connection with the schema applied idempotently."""

import os
import time
from contextlib import contextmanager
from pathlib import Path

import duckdb

from efc.config import get_settings

SCHEMA = Path(__file__).parent / "data" / "schema.sql"
DATE_COLS = ("date", "month_end", "as_of", "decided_on", "snap_date", "cycle_date", "ts")


def connect(path: Path | None = None) -> duckdb.DuckDBPyConnection:
    if path is None:
        s = get_settings()
        path = s.path(s.db_path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA.read_text())
    return con


def summary(con: duckdb.DuckDBPyConnection) -> dict[str, dict]:
    """Row count and min/max of the first date-like column per table. Nothing else."""
    out: dict[str, dict] = {}
    for (table,) in con.execute("show tables").fetchall():
        cols = [r[0] for r in con.execute(f'describe "{table}"').fetchall()]
        n = con.execute(f'select count(*) from "{table}"').fetchone()[0]
        info: dict = {"rows": n}
        dcol = next((c for c in DATE_COLS if c in cols), None)
        if dcol and n:
            lo, hi = con.execute(f'select min("{dcol}"), max("{dcol}") from "{table}"').fetchone()
            info.update(col=dcol, min=str(lo), max=str(hi))
        out[table] = info
    return out


def insert_df(con: duckdb.DuckDBPyConnection, sql: str, df, name: str = "_df") -> None:
    """Run `sql` (which selects from `name`) with `df` registered, on a fresh cursor.

    A cursor avoids DuckDB 2.x refusing register() while another result is open.
    """
    cur = con.cursor()
    try:
        cur.register(name, df)
        cur.execute(sql)
    finally:
        cur.close()


@contextmanager
def transaction(con: duckdb.DuckDBPyConnection):
    """All statements inside are committed together, or none of them."""
    con.execute("begin transaction")
    try:
        yield con
    except BaseException:
        con.execute("rollback")
        raise
    con.execute("commit")


LOCK_EXPIRES_S = 3600  # no job runs this long; an older lock was left by a crash


@contextmanager
def write_lock(path: Path | None = None, wait_s: float = 600):
    """One writer at a time across Windows and Docker. DuckDB's own file lock does not hold across
    the Docker Desktop bind mount (tested 2 Dec 2026), so a lock file next to the database does."""
    if path is None:
        s = get_settings()
        path = s.path(s.db_path)
    lock = Path(f"{path}.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - lock.stat().st_mtime > LOCK_EXPIRES_S:
                    lock.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise RuntimeError(f"database in use by another process ({lock})") from None
            time.sleep(2)
    try:
        os.write(fd, f"pid {os.getpid()}".encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)
