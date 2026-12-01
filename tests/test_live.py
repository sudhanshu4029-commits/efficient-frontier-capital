import json
import subprocess
from datetime import date, datetime

import pytest

from efc.live import alerts
from efc.live.calendar import is_trading_day, last_trading_day
from efc.live.hashlog import commit_hash, sha256_file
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


def test_push_pending_publishes_once_and_detects_tamper(con, tmp_path, alerts_seen):
    from efc.live.hashlog import push_pending

    repo = tmp_path / "tr"
    repo.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
        subprocess.run(["git", *a], cwd=repo, check=True)
    r = weekly_b(con, datetime(2020, 12, 31, 19, 0), holidays=HOL, snap_dir=tmp_path / "s")
    assert len(push_pending(con, repo)) == 1
    assert push_pending(con, repo) == []
    con.execute("update live_snapshots set pushed = false")
    r.snapshot_path.write_text("{}")
    with pytest.raises(RuntimeError):
        push_pending(con, repo)
