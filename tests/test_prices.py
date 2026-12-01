from datetime import date

import numpy as np
import pandas as pd
import pytest

from efc.data.checks import estimation_mask, flag_outliers, store_flags
from efc.data.prices import monthly_returns, store_prices, store_returns
from efc.db import connect


def _daily(symbol, dates, prices):
    return pd.DataFrame({"date": pd.to_datetime(dates), "ticker": symbol, "open": prices,
                         "close": prices, "adj_close": prices, "volume": 1000.0})


def test_month_end_label_is_calendar_end():
    # last trading day of Nov 2024 is the 29th; label must be 2024-11-30
    d = _daily("AAA", ["2024-10-30", "2024-10-31", "2024-11-28", "2024-11-29"], [100, 100, 108, 110])
    r = monthly_returns(d)
    assert list(r["month_end"]) == [pd.Timestamp("2024-11-30")]
    assert r["ret"].iloc[0] == pytest.approx(0.10)
    assert list(r.columns) == ["month_end", "symbol", "ret"]


def test_no_duplicate_month_symbol():
    d = pd.concat([_daily("AAA", ["2024-01-31", "2024-02-29", "2024-02-29"], [1, 2, 2]),
                   _daily("BBB", ["2024-01-31", "2024-02-29"], [1, 3])])
    r = monthly_returns(d)
    assert not r.duplicated(["month_end", "symbol"]).any()


def test_outlier_flagged_and_masked(tmp_path):
    rets = pd.DataFrame({"month_end": pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-31"]),
                         "symbol": ["AAA", "AAA", "AAA"], "ret": [0.02, -0.55, 0.01]})
    flags = flag_outliers(rets, threshold=0.50)
    assert len(flags) == 1 and flags.iloc[0]["symbol"] == "AAA"
    mask = estimation_mask(rets, flags)
    assert list(mask) == [True, False, True]
    con = connect(tmp_path / "t.duckdb")
    store_flags(con, flags)
    store_flags(con, flags)
    assert con.execute("select count(*) from data_flags").fetchone()[0] == 1


def test_store_prices_and_returns_idempotent(tmp_path):
    con = connect(tmp_path / "t.duckdb")
    d = _daily("AAA", ["2024-01-31", "2024-02-29"], [100.0, 105.0])
    store_prices(con, d)
    store_prices(con, d)
    assert con.execute("select count(*) from prices_daily").fetchone()[0] == 2
    store_returns(con, monthly_returns(d))
    store_returns(con, monthly_returns(d))
    assert con.execute("select ret from returns_monthly").fetchone()[0] == pytest.approx(0.05)
    assert np.isfinite(con.execute("select count(*) from returns_monthly").fetchone()[0])
    assert con.execute("select min(date) from prices_daily").fetchone()[0] == date(2024, 1, 31)


def test_incomplete_day_rows_dropped(tmp_path):
    con = connect(tmp_path / "t.duckdb")
    d = _daily("AAA", ["2024-01-30", "2024-01-31"], [100.0, 101.0])
    d.loc[1, ["close", "adj_close"]] = np.nan  # intraday pull: no close yet
    store_prices(con, d)
    assert con.execute("select max(date) from prices_daily").fetchall()[0][0] == date(2024, 1, 30)
    r = monthly_returns(d)
    assert r.empty or r["ret"].notna().all()


def test_daily_jump_flags_unadjusted_bonus():
    from efc.data.checks import flag_daily_jumps

    # 1:1 bonus left unadjusted: price halves overnight while the stock rises over the month
    d = _daily("AAA", ["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-29"], [100, 100, 50, 60])
    f = flag_daily_jumps(d, threshold=0.35)
    assert list(f["symbol"]) == ["AAA"] and str(f["month_end"].iloc[0].date()) == "2024-02-29"
    assert f["kind"].iloc[0] == "daily_jump_gt_35pct"
