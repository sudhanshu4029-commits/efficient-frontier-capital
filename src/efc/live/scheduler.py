"""Scheduler (APScheduler, Asia/Kolkata). Runs in the long-lived app container. Its jobs and the
command line take efc.db.write_lock, so only one process writes data/efc.duckdb at a time.

- 18:30, 20:30, 22:30 and 07:45: refresh if the last finished session is not complete in the
  database, then settle pending orders. Several tries, because Yahoo can publish the close late.
- No decision before settings.live_start. The first one runs that evening, after the refresh.
- 09:00 Mon–Fri: strategy B decision. weekly_b itself allows one per ISO week, so a Monday holiday,
  a PC that was off or stale data still gets exactly one decision later that week.
- On start: both, as catch-up."""

import logging
import os
from pathlib import Path

from efc.config import get_settings
from efc.live import alerts
from efc.live.calendar import IST, expected_close, is_trading_day, now_ist

log = logging.getLogger("efc.scheduler")
REFRESH_TIMES = ((18, 30), (20, 30), (22, 30), (7, 45))


def refresh_and_settle() -> None:
    from efc.data.load import refresh
    from efc.db import connect, write_lock
    from efc.live.jobs import data_problems, settle_pending

    s = get_settings()
    with write_lock():
        con = connect()
        try:
            through = expected_close(now_ist())
            if data_problems(con, through):
                refresh(con, s.path(s.raw_dir), download=True, through=through)
            settle_pending(con, s)
            decide(con, now_ist(), morning=False)
        finally:
            con.close()


def decide(con, now, morning: bool) -> None:
    """Mornings: the weekly decision. Evenings: only the very first one, so book B starts from the
    go-live day's own close. Nothing happens before settings.live_start."""
    from efc.live import jobs

    if now < get_settings().live_start or (morning and not is_trading_day(now.date())):
        return
    first = not con.execute("select 1 from pending_orders where book = 'B' limit 1").fetchall()
    if morning or first:
        repo = os.environ.get("EFC_TRACK_REPO")
        jobs.weekly_b(con, now, track_repo=Path(repo) if repo else None)


def weekly_if_due() -> None:
    from efc.db import connect, write_lock

    with write_lock():
        con = connect()
        try:
            decide(con, now_ist(), morning=True)
        finally:
            con.close()


def guarded(job):
    """A failed job alerts and is retried at its next slot; it never stops the scheduler."""
    def run():
        try:
            job()
        except Exception as e:
            log.exception("%s failed", job.__name__)
            alerts.send(f"JOB_FAILED {job.__name__}: {type(e).__name__}: {e}")
    return run


def main() -> None:
    from apscheduler.schedulers.blocking import BlockingScheduler

    logging.basicConfig(level=logging.INFO)
    sch = BlockingScheduler(timezone=IST, job_defaults={"coalesce": True,
                                                        "misfire_grace_time": 6 * 3600})
    for h, m in REFRESH_TIMES:
        sch.add_job(guarded(refresh_and_settle), "cron", hour=h, minute=m, id=f"refresh_{h:02d}{m}")
    sch.add_job(guarded(weekly_if_due), "cron", day_of_week="mon-fri", hour=9, minute=0,
                id="weekly_b")
    guarded(refresh_and_settle)()
    guarded(weekly_if_due)()
    sch.start()
