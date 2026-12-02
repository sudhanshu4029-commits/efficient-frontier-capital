"""The steps of a cycle, their record, and the AI half of the work.

A finished step is a row in cycle_steps (so a re-run skips it) and a row in audit_log."""

import json
from collections.abc import Callable
from datetime import date, datetime, timedelta
from enum import Enum

from efc import audit
from efc.desks.advocate import apply_challenge, challenge
from efc.desks.analyst import LOOKBACK, analyst_views, used_urls
from efc.desks.events import load_events, process_events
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
LABEL_LIMIT = 10  # the intake job labels through the day; this only catches the last few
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


def prepare_ai(
    con, day: date, clock: Callable[[], datetime], mode: str = "live", sources=None
) -> bool:
    """Intake to checked AI views, each step once per cycle date. False if a model was missing at
    any point; whatever was finished before that still counts."""
    if sources is None:
        from efc.desks.intake import BSEAnnouncements, NSEAnnouncements, RssNews

        sources = [NSEAnnouncements(), BSEAnnouncements(), RssNews()]
    began, ok = datetime.now(), True
    if done(con, day, Step.INTAKE) is None:
        purge_tmp()
        new = intake(con, sources, clock() - timedelta(days=7)) if sources else []
        finish(con, day, Step.INTAKE, ALL, {"new": len(new)})
    if done(con, day, Step.TRIAGE) is None:
        finish(con, day, Step.TRIAGE, ALL, {"kept": len(run_triage(con))})
    if done(con, day, Step.LABEL) is None:
        finish(con, day, Step.LABEL, ALL, {"new_events": process_events(con, limit=LABEL_LIMIT)})
    for sector in _sectors_to_read(con, clock()):
        desk = f"sector:{sector}"
        if done(con, day, Step.ANALYSE, desk) is None:
            before = _outages(con, began)
            drafts = analyst_views(con, sector, clock(), mode)
            if _outages(con, began) > before:
                break  # not marked as read: this sector is tried again next cycle
            finish(
                con,
                day,
                Step.ANALYSE,
                desk,
                {"views": [v.model_dump(mode="json") for v in drafts]},
                note={"views": [v.id for v in drafts]},
            )
    for desk, raw in con.execute(
        "select book, payload from cycle_steps where cycle_date = ? and step = 'ANALYSE' "
        "order by book",
        [day],
    ).fetchall():
        if done(con, day, Step.CHECK, desk) is None:
            ok &= _challenge_and_check(con, day, desk, json.loads(raw)["views"], clock)
    return ok and _outages(con, began) == 0


def _outages(con, since: datetime) -> int:
    return con.execute(
        "select count(*) from audit_log where status = 'llm_unavailable' and ts >= ?", [since]
    ).fetchall()[0][0]


def _challenge_and_check(con, day: date, desk: str, drafts: list[dict], clock) -> bool:
    """A view that fails the checks is stored as rejected and never challenged. With no advocate the
    view stands as drafted, and the log says so."""
    out, all_challenged = [], True
    for raw in drafts:
        v = View(**raw)
        if con.execute("select 1 from views where id = ?", [v.id]).fetchall():
            continue  # finished before a crash
        r = check_view(con, v, clock())
        if not r.ok:
            save_view(con, v.model_copy(update={"status": "rejected"}))
            out.append({"view": v.id, "rejected": r.reasons})
            continue
        try:
            ch = challenge(v)
        except LLMUnavailable as e:
            all_challenged = False
            save_view(con, v)
            out.append({"view": v.id, "challenge": f"unavailable: {e.reason}"})
            continue
        used = apply_challenge(con, v, ch)
        out.append({"view": v.id, "challenge": ch.strength, "used": used.id})
    finish(con, day, Step.CHALLENGE, desk, {"views": out})
    finish(con, day, Step.CHECK, desk, {"views": len(out)})
    return all_challenged
