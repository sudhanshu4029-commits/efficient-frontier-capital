"""Schedulers (APScheduler, Asia/Kolkata), one per container. efc.db.write_lock keeps their database
work apart, and a desk lets go of it between short turns.

core (no model needed, so nothing about a model can stop it)
- 18:30, 20:30, 22:30, 07:45: refresh if the last session is incomplete, settle, mark, thesis alerts
- 09:00: weekly decision of books B, C and H. The cycle allows one per ISO week, so after a Monday
  holiday, a PC that was off or stale data there is still exactly one, later that week
- 19:00 on the first trading day of the month: factsheets

desks (Claude login and Ollama)
- every two hours 09:30–17:00 and 20:00: filings and news, labelled by the local model
- 08:00: analysts and devil's advocate. 09:02: books E and HE, then the committee memo

Nothing is decided before settings.live_start; the first decisions are made that same evening."""

import logging
import os
from pathlib import Path

from efc.config import get_settings
from efc.live import alerts
from efc.live.calendar import IST, expected_close, first_trading_day, is_trading_day, now_ist

log = logging.getLogger("efc.scheduler")
ROLE_BOOKS = {"core": ("B", "C", "H"), "desks": ("E", "HE")}
TURN = 3  # filings labelled per turn (under two minutes on this PC)


def _with_db(work):
    from efc.db import connect, write_lock
    from efc.llm import gateway

    with write_lock():
        con = connect()
        gateway.configure(con=con)
        try:
            return work(con)
        finally:
            gateway.configure(reset=True)
            con.close()


def refresh_and_settle() -> None:
    from efc.data.load import refresh
    from efc.live.jobs import data_problems, settle_pending

    s = get_settings()

    def work(con):
        through = expected_close(now_ist())
        if data_problems(con, through):
            refresh(con, s.path(s.raw_dir), download=True, through=through)
        settle_pending(con, s)
        decide(con, now_ist(), morning=False)
        send_thesis_alerts(con, through)

    _with_db(work)


def send_thesis_alerts(con, day) -> None:
    from efc.research import thesis

    before = con.execute("select count(*) from alerts").fetchall()[0][0]
    thesis.run_thesis_checks(con, day)
    new = con.execute("select symbol, kind, detail from alerts order by created_at").fetchall()[
        before:
    ]
    for sym, kind, detail in new:
        alerts.send(f"THESIS {sym} {kind}: {detail}")


def decide(con, now, morning: bool, role: str = "core") -> None:
    """Mornings: the weekly decisions. Evenings: only a book's very first one, so every book starts
    from the go-live day's own close. Nothing happens before settings.live_start."""
    from efc.cio import cycle

    if now < get_settings().live_start or (morning and not is_trading_day(now.date())):
        return
    begun = {r[0] for r in con.execute("select distinct book from pending_orders").fetchall()}
    books = tuple(b for b in ROLE_BOOKS[role] if morning or b not in begun)
    if not books:
        return
    before = con.execute("select count(*) from live_snapshots").fetchall()[0][0]
    repo = os.environ.get("EFC_TRACK_REPO")
    cycle.run_cycle(con, now.date(), books, track_repo=Path(repo) if repo else None)
    after = con.execute("select count(*) from live_snapshots").fetchall()[0][0]
    if after > before and not repo:
        alerts.send(
            f"{after - before} new snapshot hash(es) to publish from the PC: "
            "uv run efc live push-pending track-record"
        )


def committee(role: str) -> None:
    def work(con):
        decide(con, now_ist(), morning=True, role=role)
        day = now_ist().date()
        made = con.execute(
            "select count(*) from cycle_steps where cycle_date = ? and step = 'TRADE'", [day]
        ).fetchall()[0][0]
        if role == "desks" and made:
            from efc.desks.ic_memo import ic_memo

            alerts.send(f"Committee memo ready: {ic_memo(con, day).name}")

    _with_db(work)


def _waiting(con) -> int:
    return con.execute("select count(*) from events_raw where status = 'kept'").fetchall()[0][0]


def label_backlog(clock=now_ist) -> None:
    """Label waiting filings a few at a time, letting go of the database in between. Stops before
    the committee, and when a turn gets nowhere (the model is down or a download keeps failing)."""
    from efc.desks import events

    left = _with_db(_waiting)
    while left:
        now = clock()
        if (8, 45) <= (now.hour, now.minute) < (9, 20):
            return
        _with_db(lambda con: events.process_events(con, limit=TURN))
        before, left = left, _with_db(_waiting)
        if left >= before:
            return


def take_in() -> None:
    from datetime import timedelta

    from efc.cio.notify import budget_alert
    from efc.desks.intake import BSEAnnouncements, NSEAnnouncements, RssNews, intake, purge_tmp
    from efc.desks.triage import run_triage

    def work(con):
        purge_tmp()
        intake(
            con, [NSEAnnouncements(), BSEAnnouncements(), RssNews()], now_ist() - timedelta(days=7)
        )
        run_triage(con)
        budget_alert(con, now_ist())

    _with_db(work)
    label_backlog()


def prepare() -> None:
    """Analysts and advocate before the committee, so 09:02 only has to do arithmetic."""
    from efc.cio.steps import prepare_ai

    now = now_ist()
    if now >= get_settings().live_start and is_trading_day(now.date()):
        label_backlog()
        _with_db(lambda con: prepare_ai(con, now.date(), now_ist))


def monthly() -> None:
    from efc.performance.factsheet import monthly_pack

    today = now_ist().date()
    if today == first_trading_day(today):
        for p in _with_db(lambda con: monthly_pack(con, today)):
            alerts.send(f"Factsheet ready: {p.name}")


def evening_start() -> None:
    """Books E and HE on the go-live evening, once the day's close is in."""
    _with_db(lambda con: decide(con, now_ist(), morning=False, role="desks"))


def jobs_for(role: str) -> list[tuple[str, str, object]]:
    """(name, HH:MM, function). Every job runs daily and decides itself whether there is work."""
    if role == "core":
        return [
            *[("refresh", t, refresh_and_settle) for t in ("18:30", "20:30", "22:30", "07:45")],
            ("committee", "09:00", lambda: committee("core")),
            ("monthly", "19:00", monthly),
        ]
    return [
        ("prepare", "08:00", prepare),
        ("committee", "09:02", lambda: committee("desks")),
        *[("intake", t, take_in) for t in ("09:30", "11:00", "13:00", "15:00", "17:00", "20:00")],
        *[("evening_start", t, evening_start) for t in ("19:15", "21:00", "23:00")],
    ]


def guarded(name: str, job):
    """A failed job alerts and is retried at its next slot; it never stops the scheduler."""

    def run():
        try:
            job()
        except Exception as e:
            log.exception("%s failed", name)
            alerts.send(f"JOB_FAILED {name}: {type(e).__name__}: {e}")

    return run


def main(role: str = "core") -> None:
    from apscheduler.executors.pool import ThreadPoolExecutor
    from apscheduler.schedulers.blocking import BlockingScheduler

    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines would show the bot's URL
    sch = BlockingScheduler(
        timezone=IST,
        executors={"default": ThreadPoolExecutor(1)},
        job_defaults={"coalesce": True, "misfire_grace_time": 6 * 3600},
    )
    todo = jobs_for(role)
    for name, at, job in todo:
        h, m = at.split(":")
        sch.add_job(guarded(name, job), "cron", hour=int(h), minute=int(m), id=f"{name}_{at}")
    if role == "core":  # catch-up after the PC was off
        guarded("refresh", refresh_and_settle)()
        guarded("committee", lambda: committee("core"))()
    else:
        guarded("intake", take_in)()
        guarded("prepare", prepare)()
        guarded("committee", lambda: committee("desks"))()
    sch.start()
