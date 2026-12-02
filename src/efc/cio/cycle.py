"""The CIO: the weekly order of work, in plain Python. People and AI propose, the math sizes, risk
and compliance can veto. Every (cycle date, step, book) runs once; a re-run resumes where it was.

Books that need no model decide first, so a slow or missing model can never delay book B."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from efc import audit
from efc.cio.steps import Step, done, finish, prepare_ai
from efc.config import get_settings
from efc.db import transaction
from efc.execution.marking import mark_book
from efc.live import alerts, jobs
from efc.live.calendar import expected_close, now_ist
from efc.live.hashlog import export_hashes
from efc.risk.compliance import compliance_check
from efc.risk.limits import check_limits
from efc.views.schema import View
from efc.views.to_bl import BOOK_SOURCES

BOOKS = ("B", "C", "E", "H", "HE")


@dataclass
class CycleResult:
    per_book_status: dict[str, str] = field(default_factory=dict)  # traded|held|vetoed|stale_data
    ai_available: bool = True
    snapshots: dict[str, Path] = field(default_factory=dict)


def _construct(con, day: date, book: str, ts: datetime, as_of: date, s) -> dict:
    """The decision as plain data. A stored one is reused only if it used the same close."""
    old = done(con, day, Step.CONSTRUCT, book)
    if old and old["as_of"] == str(as_of):
        return old
    with transaction(con):
        mark_book(con, book, as_of)
    res, x, views = jobs._decide(con, as_of, ts, s, book)
    target = res.weights[res.weights > 0]
    d = {
        "as_of": str(as_of),
        "target": target.to_dict(),
        "betas": x.betas.to_dict() if x else {},
        "sectors": x.sectors.to_dict() if x else {},
        "adv": x.adv.to_dict() if x else {},
        "optimiser": res.status,
        "relaxations": list(res.relaxations),
        "held": res.status == "held",
        "views": [v.model_dump(mode="json") for v in views],
    }
    note = {k: d[k] for k in ("as_of", "optimiser", "relaxations")}
    note |= {"names": len(target), "views": [v.id for v in views]}
    finish(con, day, Step.CONSTRUCT, book, d, note=note)
    return d


def _vetoes(con, day: date, book: str, d: dict, s) -> list[str]:
    """Risk, then compliance. A held book changes nothing, so it needs neither."""
    if d["held"]:
        return []
    target = pd.Series(d["target"])
    rep = check_limits(
        target,
        pd.Series(d["betas"]),
        pd.Series(d["sectors"]),
        pd.Series(d["adv"]),
        s,
        waived=d["relaxations"],
    )
    finish(con, day, Step.RISK, book, {"breaches": rep.breaches}, "ok" if rep.passed else "vetoed")
    if not rep.passed:
        return [f"risk: {b}" for b in rep.breaches]
    rep = compliance_check(con, day, book, target, [View(**v) for v in d["views"]])
    finish(
        con,
        day,
        Step.COMPLIANCE,
        book,
        {"breaches": rep.breaches},
        "ok" if rep.passed else "vetoed",
    )
    return [f"compliance: {b}" for b in rep.breaches]


def _run_book(
    con, day: date, book: str, clock, *, holidays, snap_dir, track_repo, s, quiet: bool
) -> tuple[str, Path | None]:
    """The time on the record is read just before recording. If a session closed while the decision
    was being computed, it is computed again from the new close."""
    while True:
        ts = clock()
        as_of = expected_close(ts, holidays)
        existing = jobs._existing(con, ts, as_of, book)
        if existing:
            export_hashes(con, snap_dir)
            return existing.status, existing.snapshot_path
        problems = jobs.data_problems(con, as_of, holidays, book)
        if problems:
            step = f"weekly_{book.lower()}"
            info = {"expected_close": str(as_of)}
            audit.log(con, step, day, info, {"problems": problems}, "stale_data")
            if not quiet:
                alerts.send(
                    f"STALE_DATA {step} {day}: {'; '.join(problems)}. "
                    "No trade; it retries after the next refresh."
                )
            return "stale_data", None
        finish(con, day, Step.REFRESH, book, {"as_of": str(as_of)})
        d = _construct(con, day, book, ts, as_of, s)
        vetoes = _vetoes(con, day, book, d, s)
        if vetoes:
            w = jobs._current_weights(con, s, as_of, book)
            d = d | {
                "target": w[w > 0].to_dict() if w is not None else {},
                "held": True,
                "relaxations": [f"vetoed by {v}" for v in vetoes],
            }
        now = clock()
        if expected_close(now, holidays) == as_of:
            break
    status = "vetoed" if vetoes else "held" if d["held"] else "traded"

    def steps() -> None:
        outcome = {"outcome": status, "vetoes": vetoes, "names": len(d["target"])}
        finish(con, day, Step.TRADE, book, outcome, status)
        finish(con, day, Step.SNAPSHOT, book, {"as_of": str(as_of)})

    r = jobs.record_decision(con, book, now, as_of, d, snap_dir, track_repo, also=steps)
    if vetoes:  # after recording: a slow message must not delay the record
        alerts.send(f"VETO book {book} {day}: {'; '.join(vetoes)}. The book holds.")
    return status, r.snapshot_path


def run_cycle(
    con,
    cycle_date: date,
    books: tuple[str, ...] = BOOKS,
    mode: str = "live",
    *,
    clock: Callable[[], datetime] = now_ist,
    holidays=None,
    snap_dir: Path | None = None,
    track_repo: Path | None = None,
    settings=None,
    sources=None,
    ai: bool = True,
) -> CycleResult:
    """`clock` gives the time each decision is recorded. `sources` overrides the event feeds.
    ai=False uses the AI views already stored and asks no model."""
    s = settings or get_settings()
    snap_dir = Path(snap_dir or s.path(s.live_dir) / "snapshots")
    out = CycleResult()

    def run(book: str) -> None:
        quiet = "stale_data" in out.per_book_status.values()  # one alert says it for all
        status, path = _run_book(
            con,
            cycle_date,
            book,
            clock,
            holidays=holidays,
            snap_dir=snap_dir,
            track_repo=track_repo,
            s=s,
            quiet=quiet,
        )
        out.per_book_status[book] = status
        if path:
            out.snapshots[book] = path

    with_ai = [b for b in books if "ai" in BOOK_SOURCES[b]]
    for b in books:
        if b not in with_ai:
            run(b)
    if with_ai:
        undecided = [
            b
            for b in with_ai
            if not jobs._existing(con, clock(), expected_close(clock(), holidays), b)
        ]
        if ai and undecided and "stale_data" not in out.per_book_status.values():
            out.ai_available = prepare_ai(con, cycle_date, clock, mode, sources)
        for b in with_ai:
            run(b)
    return out
