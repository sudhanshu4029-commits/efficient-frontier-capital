import json
import subprocess
from datetime import date, datetime

import pytest

from efc.config import get_settings
from efc.live import alerts, jobs
from efc.live.calendar import is_trading_day, last_trading_day
from efc.live.hashlog import commit_hash, push_pending, sha256_file
from efc.live.jobs import settle_pending, weekly_b
from efc.live.snapshot import snapshot
from tests.test_walkforward import build

HOL = {date(2020, 12, 25)}


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "l.duckdb")


@pytest.fixture
def alerts_seen(monkeypatch):
    seen = []
    monkeypatch.setattr(alerts, "send", lambda msg: seen.append(msg))
    return seen


def test_calendar():
    assert not is_trading_day(date(2020, 12, 25), HOL)
    assert not is_trading_day(date(2020, 12, 26), HOL)
    assert last_trading_day(date(2020, 12, 28), HOL, include=False) == date(2020, 12, 24)


def test_stale_data_blocks_trading(con, tmp_path, alerts_seen):
    con.execute("delete from prices_daily where date > '2020-12-24'")
    r = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=tmp_path)
    assert r.status == "stale_data" and r.snapshot_path is None
    assert con.execute("select count(*) from pending_orders").fetchall()[0][0] == 0
    assert con.execute("select count(*) from audit_log where step='weekly_b' and status='stale_data'").fetchall()[0][0] == 1
    assert alerts_seen and "STALE_DATA" in alerts_seen[0]


def test_weekly_b_decides_snapshots_and_is_idempotent(con, tmp_path, alerts_seen):
    r1 = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=tmp_path)
    assert r1.status in ("traded", "held")
    assert r1.snapshot_path.name == "B_2020-12-31.json"
    snap = json.loads(r1.snapshot_path.read_text())
    assert {"weights", "positions", "cash", "nav", "params_hash", "code_sha"} <= set(snap)
    r2 = weekly_b(con, datetime(2020, 12, 31, 20, 0), holidays=HOL, snap_dir=tmp_path)
    assert r2.status == r1.status and r2.snapshot_path == r1.snapshot_path
    assert con.execute("select count(*) from pending_orders").fetchall()[0][0] == 1


def test_settle_fills_at_next_open_once(con, tmp_path, alerts_seen):
    # decide on 2020-12-30 close; next open is 2020-12-31
    weekly_b(con, datetime(2020, 12, 30, 19, 0), holidays=HOL, snap_dir=tmp_path)
    n1 = settle_pending(con)
    n2 = settle_pending(con)
    assert n1 > 0 and n2 == 0
    fills = {r[0] for r in con.execute("select distinct fill_date from trades").fetchall()}
    assert fills == {date(2020, 12, 31)}


def test_snapshot_hash_stable(con, tmp_path):
    p1 = snapshot(con, "B", datetime(2020, 12, 31, 19), out_dir=tmp_path / "a", weights={"S01": 0.5, "S02": 0.5})
    p2 = snapshot(con, "B", datetime(2020, 12, 31, 19), out_dir=tmp_path / "b", weights={"S02": 0.5, "S01": 0.5})
    assert sha256_file(p1) == sha256_file(p2)


def test_commit_hash_appends_and_commits(tmp_path):
    repo = tmp_path / "track-record"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    snap = tmp_path / "B_2026-12-31.json"
    snap.write_text('{"a":1}')
    h = commit_hash(snap, repo_dir=repo, push=False)
    assert h == sha256_file(snap)
    assert (repo / "hashes.csv").read_text().splitlines() == ["date,book,sha256", f"2026-12-31,B,{h}"]
    commit_hash(snap, repo_dir=repo, push=False)  # same snapshot twice → one line
    assert len((repo / "hashes.csv").read_text().splitlines()) == 2
    log = subprocess.run(["git", "log", "--oneline"], cwd=repo, capture_output=True, text=True).stdout
    assert "B 2026-12-31" in log


def _repo(path):
    path.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
        subprocess.run(["git", *a], cwd=path, check=True)
    return path


def test_push_pending_publishes_once_and_detects_tamper(con, tmp_path, alerts_seen):
    repo, snaps = _repo(tmp_path / "tr"), tmp_path / "s"
    r = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=snaps)
    con.close()  # publishing must not need the database
    assert len(push_pending(snaps, repo)) == 1
    assert push_pending(snaps, repo) == []
    r.snapshot_path.write_text("{}")
    with pytest.raises(RuntimeError):
        push_pending(snaps, repo)


def _count(con, sql):
    return con.execute(sql).fetchall()[0][0]


def test_partial_download_is_stale(con, tmp_path, alerts_seen):  # C1
    con.execute("delete from prices_daily where date = '2020-12-31' and symbol >= 'S25'")
    r = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=tmp_path)
    assert r.status == "stale_data" and _count(con, "select count(*) from pending_orders") == 0


def test_old_benchmark_is_stale(con, tmp_path, alerts_seen):  # M6
    con.execute("delete from benchmark_daily where date > '2020-12-30'")
    r = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=tmp_path)
    assert r.status == "stale_data" and "benchmark" in alerts_seen[0]


def test_stale_then_fresh_trades_exactly_once(con, tmp_path, alerts_seen):  # Review Focus 1
    con.execute("create temp table keep as select * from prices_daily where date = '2020-12-30'")
    con.execute("delete from prices_daily where date >= '2020-12-30'")
    ts = datetime(2020, 12, 30, 19, 0)
    assert weekly_b(con, ts, holidays=HOL, snap_dir=tmp_path).status == "stale_data"
    con.execute("insert into prices_daily select * from keep")
    for _ in range(2):
        assert weekly_b(con, ts, holidays=HOL, snap_dir=tmp_path).status == "traded"
    assert settle_pending(con) == 0  # next open not known yet
    con.execute("insert into prices_daily select '2020-12-31'::DATE, symbol, open, close, adj_close, volume, now() from keep")
    assert settle_pending(con) > 0 and settle_pending(con) == 0


def test_crash_while_recording_leaves_nothing(con, tmp_path, alerts_seen, monkeypatch):  # I1
    ts = datetime(2020, 12, 30, 19, 0)
    with monkeypatch.context() as m:
        m.setattr(jobs, "sha256_file", lambda p: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            weekly_b(con, ts, holidays=HOL, snap_dir=tmp_path)
    assert _count(con, "select count(*) from pending_orders") == 0
    r = weekly_b(con, ts, holidays=HOL, snap_dir=tmp_path)  # the orphan file does not block a retry
    assert r.status == "traded" and _count(con, "select count(*) from live_snapshots") == 1


def test_failed_publish_keeps_the_decision(con, tmp_path, alerts_seen):  # I1
    r = weekly_b(con, datetime(2020, 12, 30, 19, 0), holidays=HOL, snap_dir=tmp_path, track_repo=tmp_path / "nope")
    assert r.status == "traded" and any("push-pending" in a for a in alerts_seen)
    assert _count(con, "select count(*) from live_snapshots") == 1


def test_one_decision_per_iso_week_and_no_overwrite(con, tmp_path, alerts_seen):  # I2, I3
    r1 = weekly_b(con, datetime(2020, 12, 30, 9, 0), holidays=HOL, snap_dir=tmp_path)
    before = r1.snapshot_path.read_bytes()
    r2 = weekly_b(con, datetime(2020, 12, 30, 19, 0), holidays=HOL, snap_dir=tmp_path)
    assert r2.snapshot_path == r1.snapshot_path and r1.snapshot_path.read_bytes() == before
    settle_pending(con)
    # Fri 1 Jan 2021 is still ISO week 2020-W53
    r3 = weekly_b(con, datetime(2021, 1, 1, 9, 0), holidays=HOL, snap_dir=tmp_path)
    assert r3.snapshot_path == r1.snapshot_path
    with pytest.raises(FileExistsError):
        snapshot(con, "B", datetime(2020, 12, 30, 20), out_dir=tmp_path, weights={})


def test_crash_during_settlement_rolls_back(con, tmp_path, alerts_seen, monkeypatch):  # I4
    weekly_b(con, datetime(2020, 12, 30, 19, 0), holidays=HOL, snap_dir=tmp_path)
    real = jobs.rebalance

    def dies_after(*a, **k):
        real(*a, **k)
        raise RuntimeError("power cut")

    monkeypatch.setattr(jobs, "rebalance", dies_after)
    assert settle_pending(con) == 0 and any("SETTLE_FAILED" in a for a in alerts_seen)
    assert _count(con, "select count(*) from trades") == 0
    monkeypatch.setattr(jobs, "rebalance", real)
    n = settle_pending(con)
    assert n > 0 and _count(con, "select count(*) from trades") == n


def test_current_weights_ignore_later_prices(con):  # M2
    con.execute("insert into positions values ('B', '2020-12-28', 'S00', 10, 1, 10, now()), ('B', '2020-12-28', 'S01', 10, 1, 10, now())")
    con.execute("insert into cash values ('B', '2020-12-28', 0, now())")
    w1 = jobs._current_weights(con, get_settings(), date(2020, 12, 29))
    con.execute("update prices_daily set close = 1e6 where symbol = 'S00' and date > '2020-12-29'")
    assert jobs._current_weights(con, get_settings(), date(2020, 12, 29))["S00"] == pytest.approx(w1["S00"])


def test_turnover_cap_is_a_monthly_budget(con):
    s = get_settings()
    con.execute("insert into nav values ('B', '2020-11-10', 1000, now())")
    ins = "insert into trades values ('B', ?, ?, 'S00', 'buy', 1, 1, ?, 0, now())"
    con.execute(ins, ["a", date(2020, 11, 10), 990.0])  # the initial build is exempt
    assert jobs.turnover_left(con, date(2020, 11, 20), s) == pytest.approx(0.30)
    con.execute("insert into nav values ('B', '2020-12-08', 1000, now())")
    con.execute(ins, ["b", date(2020, 12, 8), 200.0])
    assert jobs.turnover_left(con, date(2020, 12, 15), s) == pytest.approx(0.10)
    assert jobs.turnover_left(con, date(2021, 1, 4), s) == pytest.approx(0.30)


def test_scheduler_decides_nothing_before_go_live_and_at_once_after(con, tmp_path, alerts_seen, monkeypatch):
    from efc.live import scheduler

    made = []
    monkeypatch.setattr("efc.cio.cycle.run_cycle", lambda c, day, books, **k: made.append((day, books)))
    assert get_settings().live_start == datetime(2026, 12, 31, 15, 30)
    scheduler.decide(con, datetime(2026, 12, 28, 9, 0), morning=True)
    scheduler.decide(con, datetime(2026, 12, 31, 9, 0), morning=True)
    assert made == []
    scheduler.decide(con, datetime(2026, 12, 31, 18, 45), morning=False)  # the first decision: that evening
    assert made == [(date(2026, 12, 31), ("B", "C", "H"))]
    for b in ("B", "C"):
        con.execute("insert into pending_orders (book, decision_ts, as_of, status) values (?, '2026-12-31 18:45', '2026-12-31', 'pending')", [b])
    scheduler.decide(con, datetime(2026, 12, 31, 20, 45), morning=False)  # only the book still missing
    assert made[-1][1] == ("H",)
    con.execute("insert into pending_orders (book, decision_ts, as_of, status) values ('H', '2026-12-31 20:45', '2026-12-31', 'pending')")
    scheduler.decide(con, datetime(2027, 1, 5, 18, 45), morning=False)  # later decisions: mornings only
    assert len(made) == 2
    scheduler.decide(con, datetime(2027, 1, 4, 9, 0), morning=True)
    assert made[-1] == (date(2027, 1, 4), ("B", "C", "H"))
    scheduler.decide(con, datetime(2026, 12, 31, 19, 15), morning=False, role="desks")
    assert made[-1][1] == ("E", "HE")


@pytest.mark.parametrize("day,share", [((2027, 1, 1), 0.25), ((2027, 1, 4), 0.25), ((2027, 1, 12), 0.5), ((2027, 1, 18), 0.75),
                                       ((2027, 1, 25), 1.0), ((2026, 11, 30), 1.0), ((2026, 12, 1), 0.25), ((2026, 12, 9), 0.25),
                                       ((2027, 3, 29), 1.0), ((2027, 3, 1), 0.25)])
def test_a_quarter_of_the_months_turnover_opens_each_week(day, share):
    assert jobs.month_share(date(*day)) == share


def _budgets(monkeypatch, con, left, answers):
    """Run one decision with `left` of the month's turnover; returns (result, budgets tried)."""
    import pandas as pd

    from efc.portfolio.optimiser import OptResult

    tried, w = [], pd.Series({"S01": 1.0})
    monkeypatch.setattr(jobs, "_current_weights", lambda *a: w)
    monkeypatch.setattr(jobs, "turnover_left", lambda *a: left)

    def target(con, as_of, w_prev, s):
        tried.append(round(s.limits.max_turnover, 4))
        return OptResult(w, "relaxed" if answers[len(tried) - 1] else "optimal", answers[len(tried) - 1]), None

    monkeypatch.setattr(jobs, "b_target", target)
    res, _, _ = jobs._decide(con, date(2027, 1, 8), datetime(2027, 1, 11, 9, 0), get_settings())
    return res, tried


def test_second_week_may_use_half_less_what_was_spent(con, monkeypatch):
    res, tried = _budgets(monkeypatch, con, 0.25, [[]])  # 5% spent, 15% open
    assert (res.status, tried) == ("optimal", [0.10])


def test_week_used_up_holds_until_the_next(con, monkeypatch):
    res, tried = _budgets(monkeypatch, con, 0.15, [])
    assert (res.status, res.relaxations, tried) == ("held", ["turnover_week_used"], [])


def test_too_small_a_slice_takes_the_rest_of_the_month_before_easing_limits(con, monkeypatch):
    res, tried = _budgets(monkeypatch, con, 0.25, [["tracking_error"], []])
    assert (res.status, tried) == ("optimal", [0.10, 0.25])
    res, tried = _budgets(monkeypatch, con, 0.25, [["tracking_error"], ["tracking_error"]])
    assert (res.status, res.relaxations) == ("held", ["turnover_budget_used"])
    res, tried = _budgets(monkeypatch, con, 0.30, [["tracking_error"], ["tracking_error"]])
    assert (res.status, tried) == ("relaxed", [0.15, 0.30])
