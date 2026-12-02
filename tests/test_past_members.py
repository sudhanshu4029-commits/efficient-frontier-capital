from datetime import date

import pandas as pd
import pytest

from efc.data import load
from efc.data.load import refresh
from efc.data.membership import members_on
from efc.data.past_members import merge_past, past_symbols
from efc.db import connect
from efc.execution.marking import session_complete


@pytest.fixture
def past(raw_dir, monkeypatch, tmp_path):
    """ITC has left the index: it is gone from today's list and the daily download."""
    day = "2026-11-30"
    f = raw_dir / "nifty100" / day / "ind_nifty100list.csv"
    c = pd.read_csv(f)
    c[c["Symbol"] != "ITC"].to_csv(f, index=False)
    sh = raw_dir / "nifty100" / day / "shares.csv"
    n = pd.read_csv(sh)
    n[n["symbol"] != "ITC"].to_csv(sh, index=False)
    p = raw_dir / "prices" / day / "prices.parquet"
    d = pd.read_parquet(p)
    d[d.ticker != "ITC"].to_parquet(p)
    out = raw_dir / "past_members" / day
    out.mkdir(parents=True)
    d[d.ticker == "ITC"].to_parquet(out / "prices.parquet")
    pd.DataFrame({"symbol": ["ITC"], "sector": ["FMCG"], "shares": [1.2e10]}).to_csv(out / "names.csv", index=False)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "nifty100_changes.csv").write_text("date,symbol,action,company,source\n2024-03-28,ITC,exclude,ITC Ltd.,x.pdf\n")
    (cfg / "symbol_renames.csv").write_text("old_symbol,new_symbol\n")
    (cfg / "symbol_map.csv").write_text((load.CONFIG_DIR / "symbol_map.csv").read_text())
    monkeypatch.setattr(load, "CONFIG_DIR", cfg)
    return raw_dir, d["date"].max()


def test_past_member_has_prices_shares_and_sector(past, tmp_path):
    raw, last = past
    con = connect(tmp_path / "p.duckdb")
    out = refresh(con, raw, download=False)
    assert out["membership_mode"] == "point_in_time"
    assert "ITC" in members_on(date(2023, 6, 30), con) and "ITC" not in members_on(date(2024, 6, 28), con)
    assert con.execute("select count(*) from universe where symbol = 'ITC'").fetchall()[0][0] == 0  # live coverage ignores it
    assert con.execute("select sector from sectors where symbol = 'ITC'").fetchall() == [("FMCG",)]
    assert con.execute("select shares from shares_outstanding where symbol = 'ITC'").fetchall() == [(1.2e10,)]


def test_past_prices_stop_before_the_live_window(past, tmp_path):
    raw, last = past
    con = connect(tmp_path / "p.duckdb")
    refresh(con, raw, download=False)
    end = con.execute("select max(date) from prices_daily where symbol = 'ITC'").fetchall()[0][0]
    assert (last.date() - end).days >= 30
    assert session_complete(con, last.date())  # a past name must not make today look incomplete


def test_daily_prices_win_over_past_ones():
    d = pd.DataFrame({"date": pd.to_datetime(["2026-01-01"]), "ticker": "AAA", "close": 1.0})
    p = pd.DataFrame({"date": pd.to_datetime(["2020-01-01", "2020-01-01"]), "ticker": ["AAA", "OLD"], "close": 9.0})
    out = merge_past(d, p)
    assert sorted(out["ticker"]) == ["AAA", "OLD"] and out.set_index("ticker").loc["AAA", "close"] == 1.0


def test_past_symbols_are_ever_members_not_in_todays_list(tmp_path):
    con = connect(tmp_path / "q.duckdb")
    con.execute("insert into universe values ('TCS', 'x', 'x', 'IT', now())")
    con.execute("insert into membership values ('TCS', '2011-01-01', NULL, 't', now()), ('DLF', '2011-01-01', '2015-03-27', 't', now())")
    assert past_symbols(con) == ["DLF"]


def test_sessions_just_after_the_cut_are_complete_too(past, tmp_path):
    raw, last = past
    con = connect(tmp_path / "p.duckdb")
    refresh(con, raw, download=False)
    end = con.execute("select max(date) from prices_daily where symbol = 'ITC'").fetchall()[0][0]
    after = con.execute("select min(date) from prices_daily where date > ?", [end]).fetchall()[0][0]
    assert session_complete(con, after)


def test_past_names_do_not_hide_a_partial_download(past, tmp_path):
    raw, _ = past
    con = connect(tmp_path / "x.duckdb")
    refresh(con, raw, download=False)
    f = raw / "prices" / "2026-11-30" / "prices.parquet"
    d = pd.read_parquet(f)
    names = sorted(d.ticker.unique())
    con.execute("insert into past_universe select 'OLD' || i, 'X', now() from range(200) t(i)")
    con.execute("insert into prices_daily (symbol, date, close) select 'OLD' || i, '2020-01-01', 1 from range(200) t(i)")
    d[d.ticker.isin(names[: len(names) // 2])].to_parquet(f)
    old = pd.read_parquet(raw / "past_members" / "2026-11-30" / "prices.parquet")
    more = [old.assign(ticker=f"OLD{i}") for i in range(200)]
    pd.concat([old, *more]).to_parquet(raw / "past_members" / "2026-11-30" / "prices.parquet")
    with pytest.raises(RuntimeError, match="partial"):
        refresh(con, raw, download=False)
