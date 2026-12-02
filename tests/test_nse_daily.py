from datetime import date

import numpy as np
import pandas as pd
import pytest

from efc.data.nse_daily import apply_index, apply_prices
from efc.db import write_lock
from efc.execution.marking import mark_book
from efc.live.jobs import data_problems
from tests.test_marking import DAYS, _nav, _qty, con  # noqa: F401
from tests.test_walkforward import build

D1, D2 = pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-02")


def _raw(tmp_path, close):
    d = tmp_path / "nse_daily" / "2026-12-01"
    d.mkdir(parents=True)
    pd.DataFrame({"TckrSymb": ["AAA", "AAA"], "SctySrs": ["GB", "EQ"], "OpnPric": [1, close - 1],
                  "ClsPric": [1, close], "TtlTradgVol": [1, 1000]}).to_csv(d / "bhavcopy.csv", index=False)
    pd.DataFrame({"Index Name": ["Nifty 50", "Nifty 100"], "Closing Index Value": [5.0, 26779.9]}).to_csv(
        d / "indices.csv", index=False)
    return tmp_path


def _yahoo(close1, split2=0.0):
    return pd.DataFrame({"date": [D1, D2], "ticker": "AAA", "open": [close1 - 1, 60.0],
                         "close": [close1, 60.0], "adj_close": [close1, 60.0], "volume": 5.0,
                         "dividend": 0.0, "split": [0.0, split2]})


def test_missing_close_is_filled(tmp_path):
    out = apply_prices(_yahoo(np.nan), _raw(tmp_path, 120.0)).set_index("date")
    assert out.loc[D1, ["open", "close", "adj_close", "volume"]].tolist() == [119, 120, 120, 1000]
    assert out.loc[D2, "close"] == 60.0


def test_wrong_close_is_replaced_and_matching_one_kept(tmp_path):
    raw = _raw(tmp_path, 120.0)
    assert apply_prices(_yahoo(110.0), raw)["close"].iloc[0] == 120.0
    assert apply_prices(_yahoo(120.1), raw)["close"].iloc[0] == 120.1


def test_quoted_price_moves_to_the_split_adjusted_basis(tmp_path):
    out = apply_prices(_yahoo(np.nan, split2=2.0), _raw(tmp_path, 120.0))
    assert out["close"].iloc[0] == 60.0


def test_absent_row_is_added(tmp_path):
    out = apply_prices(_yahoo(1.0).iloc[1:], _raw(tmp_path, 120.0))
    assert out[out["date"] == D1]["close"].tolist() == [120.0]


def test_official_index_close_wins(tmp_path):
    p = pd.DataFrame({"date": [pd.Timestamp("2026-11-30"), D1], "level": [27010.2, 26357.4]})
    assert apply_index(p, _raw(tmp_path, 120.0))["level"].tolist() == [27010.2, 26779.9]


def test_unexplained_jump_blocks_until_reviewed(tmp_path):
    c = build(tmp_path / "j.duckdb")
    day = date(2020, 12, 31)
    assert data_problems(c, day) == []
    c.execute("update prices_daily set close = close / 2 where symbol = 'S03' and date = ?", [day])
    assert any("S03" in p for p in data_problems(c, day))
    c.execute("insert into data_flags values ('2020-12-31', 'S03', 'daily_jump_gt_35pct', -0.5, true, now())")
    assert data_problems(c, day) == []


def test_recorded_split_explains_the_jump(tmp_path):
    c = build(tmp_path / "k.duckdb")
    day = date(2020, 12, 31)
    c.execute("update prices_daily set close = close / 2 where symbol = 'S03' and date = ?", [day])
    c.execute("insert into corporate_actions values (?, 'S03', 0, 2.0, now())", [day])
    assert data_problems(c, day) == []


def test_late_dividend_is_credited_once(con):  # noqa: F811
    mark_book(con, "B", DAYS[2])
    q = _qty(con, DAYS[1])
    con.execute("insert into corporate_actions values (?, 'S00', 5.0, 0, now())", [DAYS[2]])  # seen a day late
    before = _nav(con, DAYS[2])
    mark_book(con, "B", DAYS[4])
    assert _nav(con, DAYS[3]) == pytest.approx(before + 5 * q)
    assert _nav(con, DAYS[4]) == pytest.approx(before + 5 * q)


def test_dividend_before_the_first_purchase_is_not_ours(con):  # noqa: F811
    con.execute("insert into corporate_actions values (?, 'S00', 5.0, 0, now())", [DAYS[1]])
    before = _nav(con, DAYS[1])
    mark_book(con, "B", DAYS[2])
    assert _nav(con, DAYS[2]) == pytest.approx(before)


def test_only_one_writer(tmp_path):
    db = tmp_path / "x.duckdb"
    with write_lock(db, wait_s=0):
        with pytest.raises(RuntimeError, match="in use"):
            with write_lock(db, wait_s=0):
                pass
    with write_lock(db, wait_s=0):
        pass


def test_lock_left_by_a_crash_is_taken_over(tmp_path):
    db, lock = tmp_path / "x.duckdb", tmp_path / "x.duckdb.lock"
    lock.write_text("dead 1")
    with write_lock(db, wait_s=20, stale_s=1):
        assert "dead" not in lock.read_text()
    assert not lock.exists()


def test_a_live_lock_is_never_taken(tmp_path):
    db = tmp_path / "x.duckdb"
    with write_lock(db, wait_s=0, beat_s=0.2):
        with pytest.raises(RuntimeError, match="in use"):
            with write_lock(db, wait_s=4, stale_s=2):
                pass


def test_release_leaves_someone_elses_lock(tmp_path):
    db, lock = tmp_path / "x.duckdb", tmp_path / "x.duckdb.lock"
    with write_lock(db, wait_s=0, beat_s=60):
        lock.write_text("other 1")
    assert lock.read_text() == "other 1"
