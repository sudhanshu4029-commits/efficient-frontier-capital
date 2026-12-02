"""The app's database access. Pages read a copy, opened read-only, so an open browser tab can never
hold up or change the live database. The one write, a human view, takes the normal write lock."""

import os
import shutil
import time
from pathlib import Path

import duckdb

from efc.config import get_settings
from efc.db import connect, write_lock
from efc.interfaces import showcase
from efc.views.store import enter_human_view

HOME = Path(__file__).parent / "app" / "Home.py"
MAX_AGE_S = 900  # a page never shows a copy older than this if the database has changed since


def _live() -> Path:
    s = get_settings()
    return s.path(s.db_path)


def _copies(folder: Path) -> list[Path]:
    return sorted(folder.glob("copy_*.duckdb"))


def current(refresh: bool = False) -> tuple[Path, str]:
    """(database the pages read, note for the reader): the masked copy in showcase mode."""
    path, note = source(refresh)
    return (showcase.masked(path), note) if showcase.enabled() else (path, note)


def source(refresh: bool = False) -> tuple[Path, str]:
    """The real copy. EFC_APP_DB names a file to use as it is."""
    if os.environ.get("EFC_APP_DB"):
        return Path(os.environ["EFC_APP_DB"]), ""
    live = _live()
    if not live.exists():
        raise FileNotFoundError(f"no database at {live}: run `uv run efc data refresh` first")
    folder = live.parent / "app"
    folder.mkdir(parents=True, exist_ok=True)
    have = _copies(folder)
    if have and not refresh:
        made = have[-1].stat().st_mtime
        if made >= live.stat().st_mtime or time.time() - made < MAX_AGE_S:
            return have[-1], ""
    new = folder / f"copy_{time.time_ns()}.duckdb"
    part = new.with_suffix(".part")
    try:
        with write_lock(live, wait_s=10):
            shutil.copyfile(live, part)
    except RuntimeError:
        if have:
            return have[-1], "The database is busy, so this page shows the last copy."
        raise
    part.rename(new)
    for old in have:
        try:
            old.unlink()
        except OSError:
            pass  # still open in another tab: removed next time
    return new, ""


def open_read_only(path: Path) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=True)


def save_human_view(raw: dict) -> str:
    if showcase.enabled():
        raise ValueError("no view can be saved in showcase mode")
    live = _live()
    with write_lock(live, wait_s=60):
        con = connect(live)
        try:
            return enter_human_view(con, raw)
        finally:
            con.close()
