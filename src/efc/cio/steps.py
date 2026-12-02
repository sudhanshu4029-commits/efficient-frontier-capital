"""The steps of a cycle, their record, and the AI half of the work.

A finished step is a row in cycle_steps (so a re-run skips it) and a row in audit_log."""

import json
from collections.abc import Callable
from datetime import date, datetime, timedelta
from enum import Enum

from efc import audit
from efc.desks.advocate import apply_challenge, challenge
from efc.desks.analyst import LOOKBACK, analyst_views, used_urls
from efc.desks.events import BAD_ANSWER, load_events, process_events
from efc.desks.intake import intake, purge_tmp
from efc.desks.triage import run_triage
from efc.llm import LLMUnavailable
from efc.views.checks import check_view
from efc.views.schema import View
from efc.views.store import save_view

Step = Enum(
    "Step",
    "REFRESH INTAKE TRIAGE LABEL ANALYSE CHALLENGE CHECK CONSTRUCT RISK COMPLIANCE TRADE SNAPSHOT "
    "REPORT",
)
LABEL_TURN = 3  # filings labelled per unit (under two minutes on this PC)
ALL = "*"  # steps shared by every book


def done(con, day: date, step: Step, book: str = ALL) -> dict | None:
    rows = con.execute(
        "select payload from cycle_steps where cycle_date = ? and step = ? and book = ?",
        [day, step.name, book],
    ).fetchall()
    return json.loads(rows[0][0]) if rows else None


def finish(
    con, day: date, step: Step, book: str, payload: dict, status: str = "ok", note=None
) -> None:
    """Mark a step done. `note` is what the audit log keeps when the payload is large."""
    con.execute(
        "insert or replace into cycle_steps values (?, ?, ?, ?, ?, ?)",
        [day, step.name, book, status, json.dumps(payload, default=str), datetime.now()],
    )
    audit.log(
        con, f"cycle:{step.name}", day, {"book": book}, payload if note is None else note, status
    )


def _sectors_to_read(con, now: datetime) -> list[str]:
    """Sectors with a material event that no AI view uses yet and no analyst has read yet."""
    sector = dict(con.execute("select symbol, sector from universe").fetchall())
    read = dict(
        con.execute(
            "select book, max(done_at) from cycle_steps where step = 'ANALYSE' group by book"
        ).fetchall()
    )
    stored = dict(con.execute("select id, created_at from events").fetchall())
    spent = used_urls(con, now)
    return sorted(
        {
            sector[e.symbol]
            for e in load_events(con, now - LOOKBACK, now)
            if e.symbol in sector
            and e.materiality != "low"
            and e.sources[0] not in spent
            and stored[e.id] > read.get(f"sector:{sector[e.symbol]}", datetime.min)
        }
    )


def ai_unit(
    con, day: date, clock: Callable[[], datetime], *, mode: str = "live", sources=None
) -> bool:
    """Do the next piece of AI work: at most one model call for an analyst or a challenge, or a few
    short ones for labels. True if it did something and should be called again. The desks let go of
    the database between units, so none of this can hold up book B."""
    if done(con, day, Step.INTAKE) is None:
        if sources is None:
            from efc.desks.intake import BSEAnnouncements, NSEAnnouncements, RssNews

            sources = [NSEAnnouncements(), BSEAnnouncements(), RssNews()]
        purge_tmp()
        new = intake(con, sources, clock() - timedelta(days=7)) if sources else []
        finish(con, day, Step.INTAKE, ALL, {"new": len(new)})
        finish(con, day, Step.TRIAGE, ALL, {"kept": len(run_triage(con))})
        return True
    if done(con, day, Step.LABEL) is None:
        waiting = "select count(*) from events_raw where status = 'kept'"
        before = con.execute(waiting).fetchall()[0][0]
        process_events(con, limit=LABEL_TURN)
        left = con.execute(waiting).fetchall()[0][0]
        if left == 0 or left == before:
            finish(con, day, Step.LABEL, ALL, {"left": left})
        return True
    if _finish_one_draft(con, day, clock):
        return True
    for sector in _sectors_to_read(con, clock()):
        desk = f"sector:{sector}"
        if done(con, day, Step.ANALYSE, desk) is not None:
            continue
        began = datetime.now()
        drafts = analyst_views(con, sector, clock(), mode)
        if outages(con, began):
            return False  # not marked as read: this sector is tried again next time
        finish(
            con,
            day,
            Step.ANALYSE,
            desk,
            {"views": [v.model_dump(mode="json") for v in drafts]},
            note={"views": [v.id for v in drafts]},
        )
        return True
    return False


def prepare_ai(
    con, day: date, clock: Callable[[], datetime], mode: str = "live", sources=None
) -> bool:
    """All of it in one go. False if a model was missing at any point; whatever was finished before
    that still counts."""
    began = datetime.now()
    while ai_unit(con, day, clock, mode=mode, sources=sources):
        pass
    return outages(con, began) == 0


def outages(con, since: datetime) -> int:
    return con.execute(
        "select count(*) from audit_log where status = 'llm_unavailable' and ts >= ?", [since]
    ).fetchall()[0][0]


def _finish_one_draft(con, today: date, clock) -> bool:
    """Check and challenge one drafted view, or close a desk whose drafts are all dealt with. Drafts
    from the last week count too: the PC may have been switched off in between."""
    rows = con.execute(
        "select a.cycle_date, a.book, a.payload from cycle_steps a where a.step = 'ANALYSE' "
        "and a.cycle_date between ?::DATE - 7 and ? and not exists (select 1 from cycle_steps c "
        "where c.step = 'CHECK' and c.cycle_date = a.cycle_date and c.book = a.book) "
        "order by a.cycle_date, a.book limit 1",
        [today, today],
    ).fetchall()
    if not rows:
        return False
    day, desk, raw = rows[0]
    drafts = [View(**v) for v in json.loads(raw)["views"]]
    stored = {r[0] for r in con.execute("select id from views").fetchall()}
    todo = [v for v in drafts if v.id not in stored]
    if todo:
        _check_and_challenge(con, today, todo[0], clock)
        return True
    finish(con, day, Step.CHALLENGE, desk, {"views": [v.id for v in drafts]})
    finish(con, day, Step.CHECK, desk, {"views": len(drafts)})
    return True


def _check_and_challenge(con, day: date, v: View, clock) -> None:
    """A view that fails the checks is stored as rejected and never challenged. With no advocate the
    view stands as drafted, and the audit log and the memo say so."""
    r = check_view(con, v, clock())
    if not r.ok:
        save_view(con, v.model_copy(update={"status": "rejected"}))
        audit.log(con, "view_check", day, {"view": v.id}, {"reasons": r.reasons}, "rejected")
        return
    try:
        ch = challenge(v)
    except LLMUnavailable as e:
        status = "bad_answer" if e.reason.endswith(BAD_ANSWER) else "llm_unavailable"
        save_view(con, v)
        audit.log(con, "advocate", day, {"view": v.id}, {"reason": e.reason}, status)
        return
    apply_challenge(con, v, ch)
