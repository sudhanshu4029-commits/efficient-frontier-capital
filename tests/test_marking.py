from datetime import date, datetime

import pandas as pd
import pytest

from efc.data.prices import store_actions
from efc.db import connect, insert_df
from efc.execution.broker import rebalance
from efc.execution.marking import mark_book
from tests.test_execution import ADV, BETAS, SECT, SYMS

DAYS = [d.date() for d in pd.bdate_range("2026-12-28", periods=5)]


@pytest.fixture
def con(tmp_path):
    """25 names at a flat price of 100; book B is built at the 29 Dec open."""
    c = connect(tmp_path / "m.duckdb")
    rows = [(d, s, 100.0, 100.0, 100.0, 1e6) for s in SYMS for d in DAYS]
    insert_df(c, "insert into prices_daily select d::DATE, s, o, c, a, v, now() from _df",
              pd.DataFrame(rows, columns=["d", "s", "o", "c", "a", "v"]))
    rebalance(c, "B", pd.Series(1 / 25, index=SYMS), datetime(2026, 12, 28, 18), betas=BETAS,
              sectors=SECT, adv=ADV)
    return c


def _nav(c, d):
    return c.execute("select nav_inr from nav where book='B' and date=?", [d]).fetchall()[0][0]


def _qty(c, d, s="S00"):
    return c.execute("select qty from positions where book='B' and date=? and symbol=?", [d, s]).fetchall()[0][0]


def test_every_session_is_marked_once(con):
    assert mark_book(con, "B", DAYS[4]) == 3
    assert mark_book(con, "B", DAYS[4]) == 0
    assert con.execute("select count(*), count(distinct date) from nav where book='B'").fetchall() == [(4, 4)]


def test_dividend_is_credited_to_cash(con):
    con.execute("insert into corporate_actions values (?, 'S00', 5.0, 0, now())", [DAYS[2]])
    q, before = _qty(con, DAYS[1]), _nav(con, DAYS[1])
    mark_book(con, "B", DAYS[3])
    assert _nav(con, DAYS[3]) == pytest.approx(before + 5.0 * q)


def test_bonus_issue_keeps_nav_continuous(con):
    # 1:1 bonus on 31 Dec. Yahoo restates the whole price history to the new share basis.
    con.execute("insert into corporate_actions values (?, 'S00', 0, 2.0, now())", [DAYS[3]])
    con.execute("update prices_daily set open = 50, close = 50, adj_close = 50 where symbol = 'S00'")
    q, before = _qty(con, DAYS[1]), _nav(con, DAYS[1])
    mark_book(con, "B", DAYS[4])
    assert [_qty(con, d) for d in DAYS[2:5]] == [q, 2 * q, 2 * q]
    for d in DAYS[2:5]:
        assert _nav(con, d) == pytest.approx(before)


def test_rebalance_applies_actions_up_to_the_fill_day(con):
    con.execute("insert into corporate_actions values (?, 'S00', 0, 2.0, now())", [DAYS[2]])
    con.execute("update prices_daily set open = 50, close = 50, adj_close = 50 where symbol = 'S00'")
    trades = rebalance(con, "B", pd.Series(1 / 25, index=SYMS), datetime(2026, 12, 29, 18), betas=BETAS,
                       sectors=SECT, adv=ADV)
    assert all(t.value_inr < 1000 for t in trades)  # only rounding trades: the bonus is not a loss


def test_thin_session_is_not_marked(con):
    con.execute("delete from prices_daily where date = ? and symbol > 'S05'", [DAYS[2]])
    mark_book(con, "B", DAYS[4])
    assert con.execute("select count(*) from nav where book='B' and date=?", [DAYS[2]]).fetchall()[0][0] == 0


def test_store_actions_keeps_only_real_events(tmp_path):
    c = connect(tmp_path / "x.duckdb")
    d = pd.DataFrame({"date": pd.to_datetime(["2026-01-01", "2026-01-02"]), "ticker": "AAA",
                      "dividend": [0.0, 3.0], "split": [0.0, 0.0]})
    assert store_actions(c, d, datetime(2026, 1, 3)) == 1
    assert c.execute("select date, dividend from corporate_actions").fetchall() == [(date(2026, 1, 2), 3.0)]
    assert store_actions(c, d.drop(columns=["dividend", "split"]), datetime(2026, 1, 3)) == 0
    assert c.execute("select count(*) from corporate_actions").fetchall()[0][0] == 0  # rebuilt each refresh


def test_held_name_without_any_price_is_an_error_not_zero(con):
    con.execute("delete from prices_daily where symbol = 'S00'")
    with pytest.raises(LookupError, match="S00"):
        mark_book(con, "B", DAYS[2])
    assert con.execute("select count(*) from nav where date = ?", [DAYS[2]]).fetchall()[0][0] == 0


def test_unexplained_jump_stops_marking_until_the_split_arrives(con):
    q, before = _qty(con, DAYS[1]), _nav(con, DAYS[1])
    con.execute("update prices_daily set open = 50, close = 50, adj_close = 50 where symbol = 'S00' and date >= ?", [DAYS[2]])
    assert mark_book(con, "B", DAYS[3]) == 0  # no false loss is recorded
    con.execute("insert into corporate_actions values (?, 'S00', 0, 2.0, now())", [DAYS[2]])
    con.execute("update prices_daily set open = 50, close = 50, adj_close = 50 where symbol = 'S00'")  # history restated
    assert mark_book(con, "B", DAYS[3]) == 2
    assert _qty(con, DAYS[2]) == 2 * q and _nav(con, DAYS[3]) == pytest.approx(before)


def test_no_fill_on_a_day_with_an_unexplained_jump(con):
    con.execute("update prices_daily set open = 50, close = 50, adj_close = 50 where symbol = 'S00' and date >= ?", [DAYS[2]])
    with pytest.raises(LookupError, match="S00"):
        rebalance(con, "B", pd.Series(1 / 25, index=SYMS), datetime(2026, 12, 29, 18), betas=BETAS, sectors=SECT, adv=ADV)


def test_late_split_only_multiplies_the_shares_held_before_it(con):
    mark_book(con, "B", DAYS[2])
    q = _qty(con, DAYS[1])
    con.execute("update positions set qty = qty + 100 where date = ? and symbol = 'S00'", [DAYS[2]])  # bought on the ex-date
    con.execute("insert into corporate_actions values (?, 'S00', 0, 2.0, now())", [DAYS[2]])
    mark_book(con, "B", DAYS[3])
    assert _qty(con, DAYS[3]) == 2 * q + 100


def test_fill_date_skips_a_stray_holiday_row(con):
    from efc.execution.broker import fill_date

    con.execute("insert into prices_daily values ('2026-12-26', 'S00', 100, 100, 100, 1, now())")
    assert fill_date(con, datetime(2026, 12, 25, 18)) == DAYS[0]
