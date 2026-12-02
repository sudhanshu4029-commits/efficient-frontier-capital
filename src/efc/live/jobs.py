"""Live jobs for strategy B.

weekly_b: decide from data as of the last close (stale data → stop), record pending orders,
write the snapshot and its hash. settle_pending: once the next open is in the database, fill
pending orders through the paper broker. Both are idempotent."""

import json
import subprocess
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from efc import audit
from efc.config import get_settings
from efc.data.load import MIN_COVERAGE
from efc.data.membership import members_on
from efc.db import transaction
from efc.execution.broker import book_state, fill_date, rebalance
from efc.execution.marking import mark_book, session_complete, unexplained_jumps
from efc.live import alerts
from efc.live.calendar import expected_close, last_trading_day, now_ist
from efc.live.hashlog import commit_hash, export_hashes, sha256_file
from efc.live.snapshot import snapshot
from efc.portfolio.optimiser import OptResult
from efc.portfolio.strategy_b import b_target

BOOK = "B"
STUCK_DAYS = 5
MIN_TURNOVER_BUDGET = 0.02  # below this, hold until the next calendar month


@dataclass
class JobResult:
    status: str  # "traded" | "stale_data" | "held"
    snapshot_path: Path | None


def data_problems(con, as_of: date, holidays=None) -> list[str]:
    """Why the data cannot support a decision as of `as_of` (empty = fresh and complete)."""
    out = []
    members = members_on(as_of, con)
    need = MIN_COVERAGE * len(members)

    def covered(sql, params=()):
        return len({r[0] for r in con.execute(sql, list(params)).fetchall()} & set(members))

    n = covered("select symbol from prices_daily where date = ?", [as_of])
    if not members or n < need:
        out.append(f"prices for {as_of}: {n}/{len(members)} members")
    n = covered("select symbol from shares_outstanding")
    if n < need:
        out.append(f"shares outstanding: {n}/{len(members)} members")
    held = book_state(con, BOOK, get_settings())[0].index
    out += unexplained_jumps(con, as_of, {*members, *held})
    # Estimation uses complete months only: the last month-end on or before as_of.
    month_end = (pd.Timestamp(as_of) + pd.offsets.MonthEnd(0)).date()
    if month_end > as_of:
        month_end = (pd.Timestamp(as_of) - pd.offsets.MonthEnd(1)).date()
    last = con.execute("select max(date) from benchmark_daily").fetchall()[0][0]
    if last is None or last < last_trading_day(month_end, holidays):
        out.append(f"benchmark ends {last}, month {month_end} is incomplete")
    for table in ("benchmark", "rf"):
        if not con.execute(f"select 1 from {table} where month_end = ?", [month_end]).fetchall():
            out.append(f"{table} has no row for {month_end}")
    return out


def _current_weights(con, settings, as_of: date) -> pd.Series | None:
    qty, cash = book_state(con, BOOK, settings)
    if qty.empty:
        return None
    px = con.execute("select symbol, last(close order by date) from prices_daily where date <= ? "
                     "group by symbol", [as_of]).df().set_index("symbol").iloc[:, 0]
    val = qty * px.reindex(qty.index)
    return val / (val.sum() + cash)


def turnover_left(con, on: date, settings) -> float:
    """What is left of the one-way turnover cap this calendar month. Initial build exempt."""
    used = con.execute("""
        select coalesce(sum(t.value_inr / n.nav_inr), 0) from trades t
        join nav n on n.book = t.book and n.date = t.fill_date
        where t.book = ? and t.side = 'buy' and year(t.fill_date) = ? and month(t.fill_date) = ?
          and t.fill_date > (select min(fill_date) from trades where book = ?)
    """, [BOOK, on.year, on.month, BOOK]).fetchall()[0][0]
    return max(0.0, settings.limits.max_turnover - float(used))


def _existing(con, run_ts: datetime, as_of: date) -> JobResult | None:
    """A decision already made this ISO week or from this close, or one still waiting to fill."""
    rows = con.execute("select decision_ts, as_of, status from pending_orders where book = ? "
                       "order by decision_ts desc", [BOOK]).fetchall()
    for ts, day, status in rows:
        if (ts.isocalendar()[:2] == run_ts.isocalendar()[:2] or day == as_of
                or status == "pending"):
            p = con.execute("select path from live_snapshots where book = ? and snap_date = ?",
                            [BOOK, ts.date()]).fetchall()
            return JobResult("held" if status == "held" else "traded", Path(p[0][0]) if p else None)
    return None


def _set_aside_orphan(con, snap_dir: Path, run_ts: datetime) -> None:
    """A file left by a crash before its decision was recorded was never part of the record."""
    f = snap_dir / f"{BOOK}_{run_ts:%Y-%m-%d}.json"
    known = con.execute("select 1 from live_snapshots where book = ? and snap_date = ?",
                        [BOOK, run_ts.date()]).fetchall()
    if f.exists() and not known:
        f.rename(f.with_suffix(f".orphan-{uuid.uuid4().hex[:8]}"))


def _decide(con, as_of: date, run_ts: datetime, s):
    w_prev = _current_weights(con, s, as_of)
    left = turnover_left(con, run_ts.date(), s)
    if w_prev is not None and left < MIN_TURNOVER_BUDGET:
        return OptResult(w_prev, "held", ["turnover_budget_used"]), None
    lim = s.limits.model_copy(update={"max_turnover": left})
    res, x = b_target(con, as_of, w_prev, s.model_copy(update={"limits": lim}))
    if w_prev is not None and res.relaxations and left < s.limits.max_turnover:
        # What is left of the month's turnover is why it is infeasible: wait, don't drop limits.
        return OptResult(w_prev, "held", ["turnover_budget_used"]), None
    return res, x


def weekly_b(con, run_ts: datetime, holidays=None, snap_dir: Path | None = None,
             track_repo: Path | None = None, settings=None) -> JobResult:
    s = settings or get_settings()
    snap_dir = Path(snap_dir or s.path(s.live_dir) / "snapshots")
    as_of = expected_close(run_ts, holidays)
    done = _existing(con, run_ts, as_of)
    if done:
        export_hashes(con, snap_dir)
        return done
    problems = data_problems(con, as_of, holidays)
    if problems:
        audit.log(con, "weekly_b", run_ts.date(), {"expected_close": str(as_of)},
                  {"problems": problems}, "stale_data")
        alerts.send(f"STALE_DATA weekly_b {run_ts:%Y-%m-%d}: {'; '.join(problems)}. "
                    "No trade; it retries after the next refresh.")
        return JobResult("stale_data", None)
    with transaction(con):
        mark_book(con, BOOK, as_of)
    res, x = _decide(con, as_of, run_ts, s)
    status = "held" if res.status == "held" else "traded"
    target = res.weights[res.weights > 0]
    _set_aside_orphan(con, snap_dir, run_ts)
    with transaction(con):  # the decision, its snapshot row and its hash are recorded together
        con.execute("insert into pending_orders values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)", [
            BOOK, run_ts, as_of, json.dumps(target.to_dict()),
            json.dumps(x.betas.to_dict() if x else {}),
            json.dumps(x.sectors.to_dict() if x else {}), json.dumps(x.adv.to_dict() if x else {}),
            json.dumps(res.relaxations), "pending" if status == "traded" else "held",
            datetime.now()])
        path = snapshot(con, BOOK, run_ts, out_dir=snap_dir, weights=target.to_dict(),
                        extra={"decision_as_of": str(as_of), "optimiser_status": res.status,
                               "relaxations": res.relaxations})
        h = sha256_file(path)
        con.execute("insert into live_snapshots values (?, ?, ?, ?, false, ?)",
                    [BOOK, run_ts.date(), str(path), h, datetime.now()])
        audit.log(con, "weekly_b", run_ts.date(), {"as_of": str(as_of)},
                  {"status": status, "optimiser": res.status, "relaxations": res.relaxations,
                   "names": int(len(target)), "sha256": h}, status)
    export_hashes(con, snap_dir)
    if res.relaxations:
        alerts.send(f"weekly_b {run_ts:%Y-%m-%d}: optimiser {res.status}, {res.relaxations}")
    if track_repo:
        try:
            commit_hash(path, track_repo)
        except (OSError, subprocess.CalledProcessError) as e:
            alerts.send(f"hash {h[:12]} recorded but not published ({type(e).__name__}); "
                        "run `efc live push-pending`")
    return JobResult(status, path)


def _sessions(con, through: date) -> list[date]:
    """Dates after the book's last mark up to `through`."""
    last = con.execute("select max(date) from cash where book = ?", [BOOK]).fetchall()[0][0]
    if last is None:
        return [through]
    return [r[0] for r in con.execute("select distinct date from prices_daily where date > ? and "
                                      "date <= ? order by 1", [last, through]).fetchall()]


def settle_pending(con, settings=None) -> int:
    """Fill pending decisions whose next open is now known. Returns trades executed."""
    s = settings or get_settings()
    rows = con.execute("select decision_ts, target, betas, sectors, adv, waived from "
                       "pending_orders where book = ? and status = 'pending' order by 1",
                       [BOOK]).fetchall()
    n = 0
    for ts, target, betas, sectors, adv, waived in rows:
        fd = fill_date(con, ts)
        if fd is None or not session_complete(con, fd):
            if (now_ist() - ts).days > STUCK_DAYS:
                alerts.send(f"settle: decision of {ts} still has no complete fill session")
            return n  # a later decision cannot fill before this one
        names = {*json.loads(target), *book_state(con, BOOK, s)[0].index}
        jumps = [j for d in _sessions(con, fd) for j in unexplained_jumps(con, d, names)]
        if jumps:
            alerts.send(f"settle {ts}: waiting, {'; '.join(jumps)}")
            return n
        with transaction(con):  # fills, positions, cash, NAV and the status move together
            trades = rebalance(con, BOOK, pd.Series(json.loads(target), dtype=float), ts,
                               betas=pd.Series(json.loads(betas)),
                               sectors=pd.Series(json.loads(sectors)),
                               adv=pd.Series(json.loads(adv)), settings=s,
                               waived=json.loads(waived))
            con.execute("update pending_orders set status = ?, settled_at = ? where book = ? and "
                        "decision_ts = ?", ["settled" if trades else "vetoed", datetime.now(),
                                             BOOK, ts])
        if not trades:
            alerts.send(f"settle {ts}: no trades (vetoed or missing prices), see audit_log")
        n += len(trades)
    latest = con.execute("select max(date) from prices_daily").fetchall()[0][0]
    if latest:
        with transaction(con):
            mark_book(con, BOOK, latest)
        held = book_state(con, BOOK, s)[0].index
        jumps = [j for d in _sessions(con, latest) for j in unexplained_jumps(con, d, held)]
        if jumps:
            alerts.send(f"marking of book {BOOK} is waiting: {'; '.join(jumps)}")
    return n
