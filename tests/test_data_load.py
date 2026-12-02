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


def test_refresh_refuses_a_shrunken_download(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    n = con.execute("select count(*) from prices_daily").fetchall()[0][0]
    new = raw_dir / "prices" / "2026-12-01"
    new.mkdir()
    d = pd.read_parquet(raw_dir / "prices" / "2026-11-30" / "prices.parquet")
    d[d.ticker.isin(["TCS", "INFY"])].to_parquet(new / "prices.parquet")
    with pytest.raises(RuntimeError, match="partial"):
        refresh(con, raw_dir, download=False)
    assert con.execute("select count(*) from prices_daily").fetchall()[0][0] == n


def test_proxy_extends_an_old_tri_file(tmp_path, raw_dir):
    new = raw_dir / "benchmark" / "2026-12-01"
    new.mkdir()
    tri = pd.read_csv(raw_dir / "benchmark" / "2026-11-30" / "tri.csv")
    last = pd.to_datetime(tri["Date"], format="%d %b %Y").max()
    days = pd.bdate_range(last, periods=3)
    pd.DataFrame({"Date": days.strftime("%Y-%m-%d"), "Close": [100.0, 110.0, 121.0]}).to_csv(
        new / "cnx100_price_proxy.csv", index=False)
    con = connect(tmp_path / "a.duckdb")
    out = refresh(con, raw_dir, download=False)
    assert out["benchmark_source"] == "niftyindices_tri+proxy_tail"
    lv = con.execute("select level from benchmark_daily order by date desc limit 3").df()["level"]
    assert lv[0] / lv[2] == pytest.approx(1.21)
    assert con.execute("select max(date) from benchmark_daily").fetchall()[0][0] == days[-1].date()


def test_expected_close_is_the_last_finished_session():
    from datetime import datetime

    from efc.live.calendar import expected_close

    assert expected_close(datetime(2026, 12, 2, 11, 0)) == date(2026, 12, 1)  # market still open
    assert expected_close(datetime(2026, 12, 2, 18, 30)) == date(2026, 12, 2)
    assert expected_close(datetime(2026, 12, 5, 12, 0)) == date(2026, 12, 4)  # Saturday


def test_price_download_covers_the_session_and_nothing_after(monkeypatch, tmp_path):
    """Yahoo's `end` is exclusive, and an open session comes back with a live price as close."""
    import yfinance

    from efc.data.prices import YFinanceSource

    class T:
        def __init__(self, t):
            pass

        def history(self, start, end, **k):
            i = pd.bdate_range("2026-11-30", "2026-12-02", name="Date")
            h = pd.DataFrame({"Open": 1.0, "Close": 1.0, "Adj Close": 1.0, "Volume": 1.0}, index=i)
            return h[h.index < pd.Timestamp(end)]

    monkeypatch.setattr(yfinance, "Ticker", T)
    d = YFinanceSource().daily(["TCS"], date(2026, 11, 30), date(2026, 12, 1))
    assert d["date"].max() == pd.Timestamp("2026-12-01")


def test_benchmark_download_retries_a_flaky_empty_reply(monkeypatch, tmp_path):
    import yfinance

    from efc.data import benchmark, prices

    calls = []

    class T:
        def __init__(self, t):
            pass

        def history(self, start, end, **k):
            calls.append(end)
            i = pd.bdate_range("2026-11-30", "2026-12-01", name="Date")
            return pd.DataFrame({"Close": [1.0, 2.0]}, index=i) if len(calls) > 1 else pd.DataFrame()

    monkeypatch.setattr(yfinance, "Ticker", T)
    monkeypatch.setattr(prices, "RETRY_WAIT", 0)
    p = benchmark.download_proxy(tmp_path, "2026-12-02", date(2026, 12, 1))
    assert len(calls) == 2 and len(pd.read_csv(p)) == 2


def test_iso_dates_in_a_benchmark_file_are_not_day_first(tmp_path):
    from efc.data.benchmark import parse_tri_csv

    (tmp_path / "a.csv").write_text("Date,Close\n2026-11-12,1\n2026-11-30,2\n2026-12-01,3\n")
    assert [str(d.date()) for d in parse_tri_csv(tmp_path / "a.csv")["date"]] == ["2026-11-12", "2026-11-30", "2026-12-01"]
    (tmp_path / "b.csv").write_text("Date,Total Returns Index\n12 Nov 2026,1\n30 Nov 2026,2\n")
    assert str(parse_tri_csv(tmp_path / "b.csv")["date"].iloc[0].date()) == "2026-11-12"
    (tmp_path / "c.csv").write_text("Date,Total Returns Index\n12-11-2026,1\n30-11-2026,2\n")
    assert str(parse_tri_csv(tmp_path / "c.csv")["date"].iloc[0].date()) == "2026-11-12"


def test_a_held_name_that_left_the_download_keeps_its_history(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    con.execute("insert into positions values ('B', '2025-10-01', 'ITC', 10, 1, 10, now())")
    con.execute("insert into cash values ('B', '2025-10-01', 0, now())")
    n = con.execute("select count(*) from prices_daily where symbol = 'ITC'").fetchall()[0][0]
    f = raw_dir / "prices" / "2026-11-30" / "prices.parquet"
    d = pd.read_parquet(f)
    d[d.ticker != "ITC"].to_parquet(f)
    out = refresh(con, raw_dir, download=False)
    assert out["carried_over"] == ["ITC"]
    assert con.execute("select count(*) from prices_daily where symbol = 'ITC'").fetchall()[0][0] == n


def test_download_list_includes_held_and_pending_names(tmp_path):
    from efc.data.load import needed_symbols

    con = connect(tmp_path / "n.duckdb")
    con.execute("insert into cash values ('B', '2026-01-02', 0, now())")
    con.execute("insert into positions values ('B', '2026-01-01', 'OLD', 5, 1, 5, now()), ('B', '2026-01-02', 'HELD', 5, 1, 5, now())")
    con.execute("insert into pending_orders (book, target, status) values ('B', '{\"NEXT\": 0.1}', 'pending'), ('B', '{\"DONE\": 0.1}', 'settled')")
    assert needed_symbols(con) == {"HELD", "NEXT"}


def test_prices_of_names_in_views_are_kept_for_the_scorecard(tmp_path):
    from efc.data.load import needed_symbols

    con = connect(tmp_path / "v.duckdb")
    con.execute("insert into views (id, long, short, status) values ('a', ['LNG'], ['SHT'], 'superseded'), ('b', ['NO'], [], 'rejected')")
    con.execute("insert into cycle_steps values ('2026-12-31', 'CONSTRUCT', 'C', 'ok', '{\"views\": [{\"long\": [\"MOM\"], \"short\": [\"LOW\"]}]}', now())")
    assert needed_symbols(con) == {"LNG", "SHT", "MOM", "LOW"}
