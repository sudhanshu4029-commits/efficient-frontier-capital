"""Scheduler (APScheduler, Asia/Kolkata). Runs in the long-lived app container.

- 18:30 Mon–Fri: data refresh, then settle pending orders (trading days only).
- 09:00 Mon–Fri: strategy B decision if none exists yet this ISO week (first trading day of
  the week, so a Monday holiday or a PC that was off still gets one decision).
- On start: catch-up for both (stale-data guard stops trading until fresh data exists).
Each job opens and closes its own DuckDB connection."""

import logging
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from efc.config import get_settings
from efc.live.calendar import is_trading_day, last_trading_day

log = logging.getLogger("efc.scheduler")
IST = ZoneInfo("Asia/Kolkata")


def _now() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def refresh_and_settle() -> None:
    from efc.data.load import refresh
    from efc.db import connect
    from efc.live.jobs import settle_pending

    s = get_settings()
    con = connect()
    try:
        latest = con.execute("select max(date) from prices_daily").fetchall()[0][0]
        if latest is None or latest < last_trading_day(_now().date()):
            refresh(con, s.path(s.raw_dir), download=True)
        settle_pending(con, s)
    finally:
        con.close()


def weekly_if_due() -> None:
    from efc.db import connect
    from efc.live.jobs import weekly_b

    now = _now()
    if not is_trading_day(now.date()):
        return
    con = connect()
    try:
        y, w, _ = now.isocalendar()
        done = con.execute("select count(*) from pending_orders where book = 'B' and "
                           "year(decision_ts) = ? and weekofyear(decision_ts) = ?",
                           [y, w]).fetchall()[0][0]
        if not done:
            repo = os.environ.get("EFC_TRACK_REPO")
            weekly_b(con, now, track_repo=Path(repo) if repo else None)
    finally:
        con.close()


def main() -> None:
    from apscheduler.schedulers.blocking import BlockingScheduler

    logging.basicConfig(level=logging.INFO)
    sch = BlockingScheduler(timezone=IST, job_defaults={"coalesce": True,
                                                        "misfire_grace_time": 6 * 3600})
    sch.add_job(refresh_and_settle, "cron", day_of_week="mon-fri", hour=18, minute=30,
                id="refresh")
    sch.add_job(weekly_if_due, "cron", day_of_week="mon-fri", hour=9, minute=0, id="weekly_b")
    for job in (refresh_and_settle, weekly_if_due):  # catch-up on start
        try:
            job()
        except Exception:  # a failed catch-up must not stop the scheduler
            log.exception("catch-up %s failed", job.__name__)
    sch.start()
