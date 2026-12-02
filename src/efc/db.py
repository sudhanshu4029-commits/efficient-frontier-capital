"""DuckDB connection with the schema applied idempotently."""

import threading
import time
import uuid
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


_open_tx: set[int] = set()


@contextmanager
def transaction(con: duckdb.DuckDBPyConnection):
    """All statements inside are committed together, or none. One inside another joins it."""
    if id(con) in _open_tx:
        yield con
        return
    con.execute("begin transaction")
    _open_tx.add(id(con))
    try:
        yield con
    except BaseException:
        con.execute("rollback")
        raise
    else:
        con.execute("commit")
    finally:
        _open_tx.discard(id(con))


def _read(lock: Path) -> str | None:
    try:
        return lock.read_text()
    except OSError:
        return None


@contextmanager
def write_lock(path: Path | None = None, wait_s: float = 600, stale_s: float = 90,
               beat_s: float = 15):
    """One writer at a time across Windows and Docker. DuckDB's own file lock does not hold across
    the Docker Desktop bind mount (tested 2 Dec 2026), so a lock file next to the database does.

    The holder rewrites the file every `beat_s`. A waiter takes it over only after watching it stay
    unchanged for `stale_s`, so a slow job or a sleeping laptop never loses its lock."""
    if path is None:
        s = get_settings()
        path = s.path(s.db_path)
    lock, me = Path(f"{path}.lock"), uuid.uuid4().hex
    lock.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    seen, seen_at, took_over = None, start, False
    while True:
        try:
            with lock.open("x") as f:
                f.write(f"{me} 0")
            if took_over:  # another waiter may have done the same: only one token survives
                time.sleep(min(1.0, stale_s))
                if not (_read(lock) or "").startswith(me):
                    took_over = False
                    continue
            break
        except (FileExistsError, PermissionError):
            now, text = time.monotonic(), _read(lock)
            if text != seen:
                seen, seen_at = text, now
            elif text is not None and now - seen_at >= stale_s:
                lock.unlink(missing_ok=True)
                took_over = True
                continue
            if now - start >= wait_s:
                raise RuntimeError(f"database in use by another process ({lock})") from None
            time.sleep(min(2.0, stale_s / 4))
    stop = threading.Event()

    def beat():
        n = 0
        while not stop.wait(beat_s):
            if not (_read(lock) or me).startswith(me):
                return
            n += 1
            try:
                lock.write_text(f"{me} {n}")
            except OSError:
                pass  # momentarily open elsewhere; the next beat retries

    t = threading.Thread(target=beat, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=5)
        if (_read(lock) or "").startswith(me):
            lock.unlink(missing_ok=True)
