from datetime import datetime

import pandas as pd
import pytest

from efc.config import get_settings
from efc.db import connect, insert_df
from efc.execution.broker import rebalance
from efc.execution.costs import CostRates, cost_inr
from efc.risk.limits import check_limits

S = get_settings()
FIX_RATES = CostRates(verified_on="t", brokerage_pct=0.0003, stt_pct=0.001, stamp_buy_pct=0.00015,
                      exchange_pct=0.0000297, sebi_pct=0.000001, gst_pct=0.18, dp_sell_inr=15.93,
                      slippage_bps=5)
SYMS = [f"S{i:02d}" for i in range(25)]
SECT = pd.Series([f"SEC{i % 5}" for i in range(25)], index=SYMS)
BETAS = pd.Series(1.0, index=SYMS)
ADV = pd.Series(1e10, index=SYMS)


def test_buy_cost_hand_calc():
    v = 100_000
    brokerage, stt, stamp, exch, sebi = 30.0, 100.0, 15.0, 2.97, 0.1
    gst = 0.18 * (brokerage + exch + sebi)
    slip = 50.0
    assert cost_inr("buy", v, FIX_RATES) == pytest.approx(brokerage + stt + stamp + exch + sebi + gst + slip)


def test_round_trip_default_rates():
    r = S.costs
    rt = (cost_inr("buy", 100_000, r) + cost_inr("sell", 100_000, r)) / 100_000
    assert 0.0025 <= rt <= 0.0035


def test_limits_single_stock_breach():
    w = pd.Series(0.88 / 24, index=SYMS)
    w.iloc[0] = 0.12
    rep = check_limits(w, BETAS, SECT, ADV, S)
    assert not rep.passed and any("max_stock" in b for b in rep.breaches)
    ok = pd.Series(1 / 25, index=SYMS)
    assert check_limits(ok, BETAS, SECT, ADV, S).passed


def test_limits_waiver_skips_beta():
    w = pd.Series(1 / 25, index=SYMS)
    low = pd.Series(0.5, index=SYMS)
    assert not check_limits(w, low, SECT, ADV, S).passed
    assert check_limits(w, low, SECT, ADV, S, waived=["beta_band"]).passed


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "b.duckdb")
    days = pd.bdate_range("2026-12-28", periods=4)
    rows = []
    for k, s in enumerate(SYMS):
        for j, d in enumerate(days):
            close = 100 + k + j
            rows.append((d, s, close - 0.5, close, close, 1e6))  # open differs from close
    insert_df(c, "insert into prices_daily select d::DATE, s, o, c, a, v, now() from _df",
              pd.DataFrame(rows, columns=["d", "s", "o", "c", "a", "v"]))
    return c


def test_rebalance_blocked_on_breach(con):
    w = pd.Series(0.88 / 24, index=SYMS)
    w.iloc[0] = 0.12
    trades = rebalance(con, "B", w, datetime(2026, 12, 28, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    assert trades == []
    assert con.execute("select count(*) from trades").fetchall()[0][0] == 0


def test_rebalance_fills_next_open_and_nav_identity(con):
    w = pd.Series(1 / 25, index=SYMS)
    trades = rebalance(con, "B", w, datetime(2026, 12, 28, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    assert len(trades) == 25
    t0 = next(t for t in trades if t.symbol == "S00")
    assert str(t0.fill_date) == "2026-12-29"
    assert t0.price == pytest.approx(100 + 0 + 1 - 0.5)  # 29 Dec open, not 28 Dec close
    assert all(t.qty == int(t.qty) and t.qty > 0 for t in trades)
    nav = con.execute("select nav_inr from nav where book='B'").fetchall()[0][0]
    cash = con.execute("select cash_inr from cash where book='B'").fetchall()[0][0]
    pos = con.execute("select sum(qty * price) from positions where book='B'").fetchall()[0][0]
    assert nav == pytest.approx(cash + pos)
    assert cash > 0
    assert nav < S.nav_inr * 1.05 and nav > S.nav_inr * 0.95


def test_missing_price_does_not_freeze_book(con):
    w = pd.Series(1 / 25, index=SYMS)
    rebalance(con, "B", w, datetime(2026, 12, 28, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    con.execute("delete from prices_daily where symbol = 'S00' and date > '2026-12-29'")
    t2 = rebalance(con, "B", w, datetime(2026, 12, 29, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    assert con.execute("select count(*) from nav where book='B' and date='2026-12-30'").fetchall()[0][0] == 1
    assert all(t.symbol != "S00" for t in t2)
    held = con.execute("select qty from positions where book='B' and date='2026-12-30' and symbol='S00'").fetchall()
    assert held and held[0][0] > 0  # kept, valued at its last close


def test_frozen_dropped_name_never_overdraws_cash(con):
    w = pd.Series(1 / 25, index=SYMS)
    rebalance(con, "B", w, datetime(2026, 12, 28, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    con.execute("delete from prices_daily where symbol = 'S00' and date > '2026-12-29'")
    w2 = pd.Series(1 / 24, index=SYMS[1:])  # S00 dropped, but it cannot be sold
    assert rebalance(con, "B", w2, datetime(2026, 12, 29, 18, 0), betas=BETAS, sectors=SECT, adv=ADV)
    cash = con.execute("select cash_inr from cash where book='B' and date='2026-12-30'").fetchall()[0][0]
    assert cash >= 0
