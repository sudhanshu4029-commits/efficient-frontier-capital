"""Schedulers (APScheduler, Asia/Kolkata), one per container. efc.db.write_lock keeps their database
work apart, and a desk lets go of it between short turns.

core (no model needed, so nothing about a model can stop it)
- 18:30, 20:30, 22:30, 07:45: refresh if the last session is incomplete, settle, mark, thesis alerts
- 09:00: weekly decision of books B, C and H. The cycle allows one per ISO week, so after a Monday
  holiday, a PC that was off or stale data there is still exactly one, later that week
- 19:00 on the first trading day of the month: factsheets

desks (needs the Claude login)
- every two hours 09:30–17:00, 20:00 and 23:30 (the exchanges' feeds start afresh at midnight, and
  many results come out in the evening): filings and news, labelled by a small Claude model
- 08:00, if books E and HE have not decided this week: analysts and devil's advocate, one model call
  at a time with the database free in between, and nothing from 08:45 to 09:20
- 09:02: books E and HE from the stored views, then the committee memo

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
    cycle.run_cycle(con, now.date(), books, track_repo=Path(repo) if repo else None, ai=False)
    after = con.execute("select count(*) from live_snapshots").fetchall()[0][0]
    if after > before and not repo:
        alerts.send(
            f"{after - before} new snapshot hash(es) to publish from the PC: "
            "uv run efc live push-pending track-record"
        )


def write_memo(con, day) -> None:
    """One memo per set of decisions: written again only if another book has decided since."""
    from efc.cio.steps import ALL, Step, done, finish
    from efc.desks import ic_memo

    n = con.execute(
        "select count(*) from cycle_steps where cycle_date = ? and step = 'TRADE'", [day]
    ).fetchall()[0][0]
    old = done(con, day, Step.REPORT, ALL)
    if n and (old is None or old["books"] != n):
        p = ic_memo.ic_memo(con, day)
        finish(con, day, Step.REPORT, ALL, {"books": n, "file": p.name})
        alerts.send(f"Committee memo ready: {p.name}")


def committee(role: str) -> None:
    """Decisions only: the desks' views are already stored, so this asks no model but the writer."""
    _with_db(lambda con: decide(con, now_ist(), morning=True, role=role))
    if role == "desks":
        _with_db(lambda con: write_memo(con, now_ist().date()))


def _near_committee(now) -> bool:
    return (8, 45) <= (now.hour, now.minute) < (9, 20)


def _waiting(con) -> int:
    return con.execute("select count(*) from events_raw where status = 'kept'").fetchall()[0][0]


def label_backlog(clock=now_ist) -> None:
    """Label waiting filings a few at a time, letting go of the database in between. Stops before
    the committee, and when a turn gets nowhere (the model is down or a download keeps failing)."""
    from efc.desks import events

    left = _with_db(_waiting)
    while left and not _near_committee(clock()):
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
        feeds = [NSEAnnouncements(), BSEAnnouncements(), RssNews()]
        intake(con, feeds, now_ist() - timedelta(days=7))
        run_triage(con)
        budget_alert(con, now_ist())

    if not _near_committee(now_ist()):
        _with_db(work)
        label_backlog()


def _undecided(con, now) -> bool:
    """Has some AI book still to decide this ISO week?"""
    rows = con.execute("select book, decision_ts from pending_orders").fetchall()
    week = now.isocalendar()[:2]
    decided = {b for b, ts in rows if ts.isocalendar()[:2] == week}
    return not set(ROLE_BOOKS["desks"]) <= decided


def _ai_work(clock) -> None:
    """Analysts and advocate, one model call at a time with the database free in between."""
    from efc.cio import steps

    while not _near_committee(clock()):
        if not _with_db(lambda con: steps.ai_unit(con, clock().date(), clock)):
            return


def prepare(clock=now_ist) -> None:
    """Before the committee, once a week: the only job that spends Claude tokens on views."""
    now = clock()
    if now < get_settings().live_start or not is_trading_day(now.date()) or _near_committee(now):
        return
    if _with_db(lambda con: _undecided(con, now)):
        label_backlog(clock)
        _ai_work(clock)


def monthly() -> None:
    """Runs daily, works if the month's reports are missing: a PC that was off catches up."""
    import pandas as pd

    from efc.interfaces import excel_pack, letter
    from efc.performance.factsheet import monthly_pack

    today, s = now_ist().date(), get_settings()
    end = pd.Timestamp(today) - pd.offsets.MonthEnd(1)
    month = end.strftime("%Y%m")
    made = list(s.path(s.reports_dir).glob(f"factsheet_*_{month}.html"))
    if today >= first_trading_day(today) and not made:
        for p in _with_db(lambda con: monthly_pack(con, today)):
            alerts.send(f"Factsheet ready: {p.name}")
    # The go-live month has no fill (31 Dec's decision fills in January), so it has no report.
    due = today >= first_trading_day(today) and end.date() > s.live_start.date()
    if due and not (s.path(s.reports_dir) / f"ic_pack_{month}.xlsx").exists():
        p = _with_db(lambda con: excel_pack.excel_pack(con, month))
        alerts.send(f"Committee workbook ready: {p.name}")
    name = f"letter_{month}.md"
    written = (letter.DRAFTS / name).exists() or (s.path(s.reports_dir) / "letters" / name).exists()
    if due and not written:
        p = _with_db(lambda con: letter.draft_letter(con, month))
        alerts.send(f"Letter drafted: edit {p.name}, then `efc letter approve {month}`")


def evening_start(clock=now_ist) -> None:
    """Books E and HE on the go-live evening, once that day's close is complete."""
    from efc.live.jobs import data_problems

    now = clock()
    if now < get_settings().live_start:
        return

    def ready(con) -> bool:
        begun = {r[0] for r in con.execute("select distinct book from pending_orders").fetchall()}
        missing = set(ROLE_BOOKS["desks"]) - begun
        return bool(missing) and not data_problems(con, expected_close(now))

    if _with_db(ready):
        _ai_work(clock)
        _with_db(lambda con: decide(con, clock(), morning=False, role="desks"))
        _with_db(lambda con: write_memo(con, clock().date()))


def jobs_for(role: str) -> list[tuple[str, str, object]]:
    """(name, HH:MM, function). Every job runs daily and decides itself whether there is work."""
    if role == "core":
        return [
            *[("refresh", t, refresh_and_settle) for t in ("18:30", "20:30", "22:30", "07:45")],
            # Three tries before the 09:15 open; the first that works makes the others no-ops.
            *[("committee", t, lambda: committee("core")) for t in ("09:00", "09:06", "09:11")],
            ("monthly", "19:00", monthly),
        ]
    intake_times = ("09:30", "11:00", "13:00", "15:00", "17:00", "20:00", "23:30")
    return [
        ("prepare", "08:00", prepare),
        ("committee", "09:02", lambda: committee("desks")),
        *[("intake", t, take_in) for t in intake_times],
        *[("evening_start", t, evening_start) for t in ("19:15", "21:00", "23:00")],
    ]


def claude_login_ready() -> bool:
    """Is there a Claude login in this container (or on this PC)? Says what to do if not."""
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return True
    if (Path.home() / ".claude" / ".credentials.json").exists():
        return True
    alerts.send(
        "The AI desks have no Claude login. Run `claude setup-token` on the PC and put the token "
        "in .env as CLAUDE_CODE_OAUTH_TOKEN, then restart the desks container."
    )
    return False


def guarded(name: str, job):
    """A failed job alerts and is retried at its next slot; it never stops the scheduler."""

    def run():
        try:
            job()
        except Exception as e:
            log.exception("%s failed", name)
            alerts.send(f"JOB_FAILED {name}: {type(e).__name__}. Details are in the container log.")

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
        claude_login_ready()
        guarded("intake", take_in)()
        guarded("prepare", prepare)()
        guarded("committee", lambda: committee("desks"))()
    sch.start()
