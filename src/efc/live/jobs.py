"""Live jobs for strategy B.

weekly_b: decide from data as of the last close (stale data → stop), record pending orders,
write the snapshot and its hash. settle_pending: once the next open is in the database, fill
pending orders through the paper broker. Both are idempotent."""

import json
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from efc import audit
from efc.config import get_settings
from efc.execution.broker import book_state, fill_date, rebalance
from efc.live import alerts
from efc.live.calendar import is_trading_day, last_trading_day
from efc.live.hashlog import commit_hash, sha256_file
from efc.live.snapshot import snapshot
from efc.portfolio.strategy_b import b_target

MARKET_CLOSE = time(15, 30)
BOOK = "B"


@dataclass
class JobResult:
    status: str  # "traded" | "stale_data" | "held"
    snapshot_path: Path | None


def expected_close(run_ts: datetime, holidays=None) -> date:
    """The last session whose close must be in the database at run_ts."""
    d = run_ts.date()
    today_closed = is_trading_day(d, holidays) and run_ts.time() >= MARKET_CLOSE
    return d if today_closed else last_trading_day(d, holidays, include=False)


def _current_weights(con, settings) -> pd.Series | None:
    qty, cash = book_state(con, BOOK, settings)
    if qty.empty:
        return None
    px = con.execute("select symbol, last(close order by date) from prices_daily "
                     "group by symbol").df().set_index("symbol").iloc[:, 0]
    val = qty * px.reindex(qty.index)
    return val / (val.sum() + cash)


def weekly_b(con, run_ts: datetime, holidays=None, snap_dir: Path | None = None,
             track_repo: Path | None = None, settings=None) -> JobResult:
    s = settings or get_settings()
    as_of = expected_close(run_ts, holidays)
    done = con.execute("select status from pending_orders where book = ? and as_of = ?",
                       [BOOK, as_of]).fetchall()
    if done:
        path = con.execute("select path from live_snapshots where book = ? and snap_date = ?",
                           [BOOK, run_ts.date()]).fetchall()
        return JobResult("held" if done[0][0] == "held" else "traded",
                         Path(path[0][0]) if path else None)
    latest = con.execute("select max(date) from prices_daily").fetchall()[0][0]
    if latest is None or latest < as_of:
        audit.log(con, "weekly_b", run_ts.date(), {"expected_close": str(as_of)},
                  {"latest_price": str(latest)}, "stale_data")
        alerts.send(f"STALE_DATA weekly_b {run_ts:%Y-%m-%d}: latest price {latest}, "
                    f"need {as_of}. No trade; catch-up runs after the next refresh.")
        return JobResult("stale_data", None)
    w_prev = _current_weights(con, s)
    res, x = b_target(con, as_of, w_prev, s)
    status = "held" if res.status == "held" else "traded"
    target = res.weights[res.weights > 0] if status == "traded" else pd.Series(dtype=float)
    con.execute("insert into pending_orders values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)", [
        BOOK, run_ts, as_of, json.dumps(target.to_dict()),
        json.dumps(x.betas.to_dict() if x else {}), json.dumps(x.sectors.to_dict() if x else {}),
        json.dumps(x.adv.to_dict() if x else {}), json.dumps(res.relaxations),
        "pending" if status == "traded" else "held", datetime.now()])
    path = snapshot(con, BOOK, run_ts, out_dir=snap_dir, weights=target.to_dict(),
                    extra={"decision_as_of": str(as_of), "optimiser_status": res.status,
                           "relaxations": res.relaxations})
    h = commit_hash(path, track_repo) if track_repo else sha256_file(path)
    con.execute("insert into live_snapshots values (?, ?, ?, ?, ?, ?)",
                [BOOK, run_ts.date(), str(path), h, track_repo is not None, datetime.now()])
    audit.log(con, "weekly_b", run_ts.date(), {"as_of": str(as_of)},
              {"status": status, "optimiser": res.status, "relaxations": res.relaxations,
               "names": int(len(target)), "sha256": h}, status)
    if res.relaxations:
        alerts.send(f"weekly_b {run_ts:%Y-%m-%d}: optimiser {res.status}, {res.relaxations}")
    return JobResult(status, path)


def settle_pending(con, settings=None) -> int:
    """Fill pending decisions whose next open is now known. Returns trades executed."""
    s = settings or get_settings()
    rows = con.execute("select decision_ts, target, betas, sectors, adv, waived from "
                       "pending_orders where book = ? and status = 'pending' order by 1",
                       [BOOK]).fetchall()
    n = 0
    for ts, target, betas, sectors, adv, waived in rows:
        if fill_date(con, ts) is None:
            continue
        trades = rebalance(con, BOOK, pd.Series(json.loads(target)), ts,
                           betas=pd.Series(json.loads(betas)),
                           sectors=pd.Series(json.loads(sectors)), adv=pd.Series(json.loads(adv)),
                           settings=s, waived=json.loads(waived))
        con.execute("update pending_orders set status = ?, settled_at = ? where book = ? and "
                    "decision_ts = ?", ["settled" if trades else "vetoed", datetime.now(), BOOK,
                                         ts])
        if not trades:
            alerts.send(f"settle {ts}: no trades (vetoed or missing prices), see audit_log")
        n += len(trades)
    return n
