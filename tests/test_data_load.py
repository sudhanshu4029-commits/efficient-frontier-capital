import hashlib
from datetime import date

import pandas as pd
import pytest

from efc.data.load import refresh
from efc.db import connect


def _hash(con, table):
    df = con.execute(f"select * exclude (downloaded_at) from {table} order by all").df() \
        if "downloaded_at" in [c[0] for c in con.execute(f"describe {table}").fetchall()] \
        else con.execute(f"select * exclude (as_of) from {table} order by all").df()
    return hashlib.sha256(pd.util.hash_pandas_object(df, index=False).values.tobytes()).hexdigest()


def test_percent_stored_as_decimal(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    smb = con.execute("select smb from factors where month_end = '2020-01-31'").fetchall()[0][0]
    assert smb == pytest.approx(0.0125)
    rf = con.execute("select rf_monthly from rf where month_end = '2020-01-31'").fetchall()[0][0]
    assert rf == pytest.approx(0.005)


def test_month_ends_align(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    f = {r[0] for r in con.execute("select month_end from factors").fetchall()}
    r = {r[0] for r in con.execute("select month_end from rf").fetchall()}
    b = {r[0] for r in con.execute("select month_end from benchmark").fetchall()}
    s = {r[0] for r in con.execute("select distinct month_end from returns_monthly").fetchall()}
    assert f == r
    assert s <= b and s <= f
    assert all((pd.Timestamp(d) + pd.offsets.MonthEnd(0)).date() == d for d in f | b | s)


def test_refresh_twice_identical(tmp_path, raw_dir):
    hashes = []
    for name in ["x.duckdb", "y.duckdb"]:
        con = connect(tmp_path / name)
        refresh(con, raw_dir, download=False)
        refresh(con, raw_dir, download=False)
        hashes.append({t: _hash(con, t) for t in
                       ["prices_daily", "returns_monthly", "benchmark", "factors", "rf",
                        "universe", "membership"]})
    assert hashes[0] == hashes[1]
    con = connect(tmp_path / "x.duckdb")
    assert con.execute("select max(downloaded_at)::DATE from prices_daily").fetchall()[0][0] == date(2026, 11, 30)


def test_cap_weighted_panel_matches_tri(tmp_path, raw_dir):
    from efc.data.benchmark import panel_vs_benchmark

    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    assert panel_vs_benchmark(con) < 0.005
