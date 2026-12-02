from datetime import date

import numpy as np
import pandas as pd
import pytest

from efc.backtest.walkforward import run_strategy
from efc.db import connect, insert_df

N = 30
SYMS = [f"S{i:02d}" for i in range(N)]


def build(path):
    rng = np.random.default_rng(9)
    con = connect(path)
    days = pd.bdate_range("2015-01-01", "2020-12-31")
    mkt_d = rng.normal(0.0004, 0.01, len(days))
    betas = rng.uniform(0.7, 1.3, N)
    rows = []
    for k, s in enumerate(SYMS):
        p = 100 * np.cumprod(1 + betas[k] * mkt_d + rng.normal(0, 0.012, len(days)))
        rows.append(pd.DataFrame({"date": days, "symbol": s, "open": p, "close": p, "adj_close": p,
                                  "volume": 1e7}))
    px = pd.concat(rows)
    insert_df(con, "insert into prices_daily select date::DATE, symbol, open, close, adj_close, volume, now() from _df", px)
    px["month_end"] = px["date"] + pd.offsets.MonthEnd(0)
    lvl = px.groupby(["month_end", "symbol"])["adj_close"].last().unstack()
    rets = lvl.pct_change().iloc[1:].stack().rename("ret").reset_index()
    insert_df(con, "insert into returns_monthly select month_end::DATE, symbol, ret, now() from _df", rets)
    shares = pd.Series(rng.lognormal(20, 0.5, N), index=SYMS)
    cap = lvl * shares
    bret = ((cap.shift(1) / cap.shift(1).sum(axis=1).values[:, None]) * lvl.pct_change()).sum(axis=1).iloc[1:]
    insert_df(con, "insert into benchmark select month_end::DATE, 0, ret, 't', now() from _df",
              pd.DataFrame({"month_end": bret.index, "ret": bret.values}))
    lvl_d = px.groupby("date")["close"].mean()
    insert_df(con, "insert into benchmark_daily select d::DATE, l, 't', now() from _df",
              pd.DataFrame({"d": lvl_d.index, "l": lvl_d.values}))
    insert_df(con, "insert into rf select month_end::DATE, 0.005, 't', now() from _df",
              pd.DataFrame({"month_end": bret.index}))
    insert_df(con, "insert into universe select s, s, sec, sec, now() from _df",
              pd.DataFrame({"s": SYMS, "sec": [f"SEC{i % 6}" for i in range(N)]}))
    insert_df(con, "insert into membership select s, '2010-01-01'::DATE, NULL, 't', now() from _df",
              pd.DataFrame({"s": SYMS}))
    insert_df(con, "insert into shares_outstanding select s, n, now(), now() from _df",
              pd.DataFrame({"s": SYMS, "n": shares.values}))
    return con


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "w.duckdb")


def test_strategy_a_is_benchmark(con):
    a = run_strategy(con, "A", start=date(2018, 1, 31), end=date(2019, 12, 31))
    b = con.execute("select ret from benchmark where month_end > '2018-01-31' and month_end <= '2019-12-31' order by month_end").df()["ret"]
    assert a["nav_net"].iloc[-1] == pytest.approx(np.prod(1 + b.values))
    assert (a["turnover"] == 0).all()


def test_strategy_b_runs_after_costs(con):
    b = run_strategy(con, "B", start=date(2018, 1, 31), end=date(2019, 12, 31))
    assert len(b) == 23
    assert (b["nav_net"] <= b["nav_gross"] + 1e-12).all()
    assert b["turnover"].iloc[0] == pytest.approx(1.0)
    assert (b["turnover"].between(0, 1.0 + 1e-9)).all()
    assert b["status"].isin(["optimal", "relaxed", "held"]).all()


@pytest.mark.parametrize("book", ["B", "C"])
def test_poison_future_no_lookahead(con, book):
    clean = run_strategy(con, book, start=date(2018, 1, 31), end=date(2019, 6, 30))
    con.execute("update returns_monthly set ret = 'NaN'::DOUBLE where month_end > '2019-06-30'")
    con.execute("update prices_daily set close = 'NaN'::DOUBLE, open = 'NaN'::DOUBLE, adj_close = 'NaN'::DOUBLE, volume = 'NaN'::DOUBLE where date > '2019-06-30'")
    con.execute("update benchmark set ret = 'NaN'::DOUBLE where month_end > '2019-06-30'")
    poisoned = run_strategy(con, book, start=date(2018, 1, 31), end=date(2019, 6, 30))
    assert np.isfinite(poisoned[["nav_gross", "nav_net"]].values).all()
    pd.testing.assert_frame_equal(clean, poisoned)
