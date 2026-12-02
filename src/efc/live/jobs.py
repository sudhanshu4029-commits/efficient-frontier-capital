"""Live jobs. The order of work is in efc.cio.cycle; the pieces that touch the record are here.

A decision: decide from data as of the last close (stale data → stop), record pending orders,
write the snapshot and its hash. settle_pending: once the next open is in the database, fill
pending orders through the paper broker. Both are idempotent."""

import json
import logging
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
from efc.live.calendar import last_trading_day, now_ist
from efc.live.hashlog import commit_hash, export_hashes, sha256_file
from efc.live.snapshot import snapshot
from efc.portfolio.optimiser import OptResult
from efc.portfolio.strategy_b import b_target
from efc.views.to_bl import book_target

log = logging.getLogger("efc.jobs")
BOOK = "B"
STUCK_DAYS = 5
MIN_TURNOVER_BUDGET = 0.02  # below this, hold until the next calendar month


@dataclass
class JobResult:
    status: str  # "traded" | "stale_data" | "held"
    snapshot_path: Path | None


def data_problems(con, as_of: date, holidays=None, book: str | None = None) -> list[str]:
    """Why the data cannot support a decision as of `as_of` (empty = fresh and complete). Held names
    are those of `book`, or of every book if none is given."""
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
    held = {r[0] for r in con.execute(
        "select distinct symbol from positions p where qty > 0 and (p.book = ? or ? is null) and "
        "date = (select max(date) from cash c where c.book = p.book)", [book, book]).fetchall()}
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


def _current_weights(con, settings, as_of: date, book: str = BOOK) -> pd.Series | None:
    qty, cash = book_state(con, book, settings)
    if qty.empty:
        return None
    px = con.execute("select symbol, last(close order by date) from prices_daily where date <= ? "
                     "group by symbol", [as_of]).df().set_index("symbol").iloc[:, 0]
    val = qty * px.reindex(qty.index)
    return val / (val.sum() + cash)


def turnover_left(con, on: date, settings, book: str = BOOK) -> float:
    """What is left of the one-way turnover cap this calendar month. Initial build exempt."""
    used = con.execute("""
        select coalesce(sum(t.value_inr / n.nav_inr), 0) from trades t
        join nav n on n.book = t.book and n.date = t.fill_date
        where t.book = ? and t.side = 'buy' and year(t.fill_date) = ? and month(t.fill_date) = ?
          and t.fill_date > (select min(fill_date) from trades where book = ?)
    """, [book, on.year, on.month, book]).fetchall()[0][0]
    return max(0.0, settings.limits.max_turnover - float(used))


def month_share(on: date) -> float:
    """How much of the month's turnover is open by now: a quarter for each Monday so far (at least
    one), so the first decision can't use it all and leave later views waiting."""
    monday = on.day - on.weekday()
    weeks = (monday - 1) // 7 + 1 if monday >= 1 else 1
    return min(weeks, 4) / 4


def _existing(con, run_ts: datetime, as_of: date, book: str = BOOK) -> JobResult | None:
    """A decision already made this ISO week or from this close, or one still waiting to fill."""
    rows = con.execute("select decision_ts, as_of, status from pending_orders where book = ? "
                       "order by decision_ts desc", [book]).fetchall()
    for ts, day, status in rows:
        if (ts.isocalendar()[:2] == run_ts.isocalendar()[:2] or day == as_of
                or status == "pending"):
            p = con.execute("select path from live_snapshots where book = ? and snap_date = ?",
                            [book, ts.date()]).fetchall()
            return JobResult("held" if status == "held" else "traded", Path(p[0][0]) if p else None)
    return None


def _set_aside_orphan(con, snap_dir: Path, run_ts: datetime, book: str) -> None:
    """A file left by a crash before its decision was recorded was never part of the record."""
    f = snap_dir / f"{book}_{run_ts:%Y-%m-%d}.json"
    known = con.execute("select 1 from live_snapshots where book = ? and snap_date = ?",
                        [book, run_ts.date()]).fetchall()
    if f.exists() and not known:
        f.rename(f.with_suffix(f".orphan-{uuid.uuid4().hex[:8]}"))


def _decide(con, as_of: date, run_ts: datetime, s, book: str = BOOK):
    """(result, inputs, views used). Book B uses no views."""
    w_prev = _current_weights(con, s, as_of, book)
    cap = s.limits.max_turnover
    left = turnover_left(con, run_ts.date(), s, book)
    week = left - cap * (1 - month_share(run_ts.date()))
    budgets = [left]
    if w_prev is not None:
        if left < MIN_TURNOVER_BUDGET:
            return OptResult(w_prev, "held", ["turnover_budget_used"]), None, []
        if week < MIN_TURNOVER_BUDGET:
            return OptResult(w_prev, "held", ["turnover_week_used"]), None, []
        budgets = [week, left] if week < left else [left]
    for b in budgets:  # if the week's slice can't meet the limits, the rest of the month may
        used = s.model_copy(update={"limits": s.limits.model_copy(update={"max_turnover": b})})
        if book == BOOK:
            (res, x), views = b_target(con, as_of, w_prev, used), []
        else:
            res, x, views = book_target(con, book, as_of, run_ts, w_prev, used)
        if not res.relaxations:
            break
    if w_prev is not None and res.relaxations and left < cap:
        # What is left of the month's turnover is why it is infeasible: wait, don't drop limits.
        return OptResult(w_prev, "held", ["turnover_budget_used"]), None, []
    return res, x, views


def record_decision(con, book: str, run_ts: datetime, as_of: date, d: dict, snap_dir: Path,
                    track_repo: Path | None = None, also=None) -> JobResult:
    """Record a decision, its snapshot and its hash together. `d`: target, betas, sectors, adv,
    optimiser (status), relaxations, held. `also` runs inside the same transaction."""
    status = "held" if d["held"] else "traded"
    target, step = d["target"], f"weekly_{book.lower()}"
    _set_aside_orphan(con, snap_dir, run_ts, book)
    with transaction(con):
        con.execute("insert into pending_orders values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)", [
            book, run_ts, as_of, json.dumps(target), json.dumps(d["betas"]),
            json.dumps(d["sectors"]), json.dumps(d["adv"]), json.dumps(d["relaxations"]),
            "held" if d["held"] else "pending", datetime.now()])
        path = snapshot(con, book, run_ts, out_dir=snap_dir, weights=target,
                        extra={"decision_as_of": str(as_of), "optimiser_status": d["optimiser"],
                               "relaxations": d["relaxations"]})
        h = sha256_file(path)
        con.execute("insert into live_snapshots values (?, ?, ?, ?, false, ?)",
                    [book, run_ts.date(), str(path), h, datetime.now()])
        audit.log(con, step, run_ts.date(), {"as_of": str(as_of)},
                  {"status": status, "optimiser": d["optimiser"], "relaxations": d["relaxations"],
                   "names": len(target), "sha256": h}, status)
        if also:
            also()
    export_hashes(con, snap_dir)
    if d["relaxations"]:
        alerts.send(f"{step} {run_ts:%Y-%m-%d}: optimiser {d['optimiser']}, {d['relaxations']}")
    if track_repo:
        try:
            commit_hash(path, track_repo)
        except (OSError, subprocess.CalledProcessError) as e:
            alerts.send(f"hash {h[:12]} recorded but not published ({type(e).__name__}); "
                        "run `efc live push-pending`")
    return JobResult(status, path)


def weekly_b(con, run_ts: datetime, holidays=None, snap_dir: Path | None = None,
             track_repo: Path | None = None, settings=None) -> JobResult:
    """Strategy B's weekly decision: the CIO cycle for book B alone."""
    from efc.cio.cycle import run_cycle

    r = run_cycle(con, run_ts.date(), ("B",), clock=lambda: run_ts, holidays=holidays,
                  snap_dir=snap_dir, track_repo=track_repo, settings=settings)
    status = r.per_book_status[BOOK]
    return JobResult("held" if status == "vetoed" else status, r.snapshots.get(BOOK))


def _sessions(con, through: date, book: str) -> list[date]:
    """Dates after the book's last mark up to `through`."""
    last = con.execute("select max(date) from cash where book = ?", [book]).fetchall()[0][0]
    if last is None:
        return [through]
    return [r[0] for r in con.execute("select distinct date from prices_daily where date > ? and "
                                      "date <= ? order by 1", [last, through]).fetchall()]


def settle_pending(con, settings=None) -> int:
    """Fill every book's pending decisions whose next open is now known, then mark the books.
    Returns trades executed. One book waiting does not hold up another."""
    s = settings or get_settings()
    books = [r[0] for r in con.execute("select distinct book from pending_orders union select "
                                       "distinct book from cash order by 1").fetchall()]
    n = 0
    for b in books:
        try:
            n += _settle_book(con, b, s)
        except Exception as e:  # rolled back; tried again at the next refresh
            log.exception("settling book %s failed", b)
            alerts.send(f"SETTLE_FAILED book {b}: {type(e).__name__}")
    return n


def _settle_book(con, book: str, s) -> int:
    rows = con.execute("select decision_ts, target, betas, sectors, adv, waived from "
                       "pending_orders where book = ? and status = 'pending' order by 1",
                       [book]).fetchall()
    n = 0
    for ts, target, betas, sectors, adv, waived in rows:
        fd = fill_date(con, ts)
        if fd is None or not session_complete(con, fd):
            if (now_ist() - ts).days > STUCK_DAYS:
                alerts.send(f"settle {book}: decision of {ts} still has no complete fill session")
            return n  # a later decision cannot fill before this one
        names = {*json.loads(target), *book_state(con, book, s)[0].index}
        jumps = [j for d in _sessions(con, fd, book) for j in unexplained_jumps(con, d, names)]
        if jumps:
            alerts.send(f"settle {book} {ts}: waiting, {'; '.join(jumps)}")
            return n
        with transaction(con):  # fills, positions, cash, NAV and the status move together
            trades = rebalance(con, book, pd.Series(json.loads(target), dtype=float), ts,
                               betas=pd.Series(json.loads(betas)),
                               sectors=pd.Series(json.loads(sectors)),
                               adv=pd.Series(json.loads(adv)), settings=s,
                               waived=json.loads(waived))
            con.execute("update pending_orders set status = ?, settled_at = ? where book = ? and "
                        "decision_ts = ?", ["settled" if trades else "vetoed", datetime.now(),
                                             book, ts])
        if not trades:
            alerts.send(f"settle {book} {ts}: no trades (vetoed or missing prices), see audit_log")
        n += len(trades)
    latest = con.execute("select max(date) from prices_daily").fetchall()[0][0]
    if latest:
        with transaction(con):
            mark_book(con, book, latest)
        held = book_state(con, book, s)[0].index
        jumps = [j for d in _sessions(con, latest, book) for j in unexplained_jumps(con, d, held)]
        if jumps:
            alerts.send(f"marking of book {book} is waiting: {'; '.join(jumps)}")
    return n
