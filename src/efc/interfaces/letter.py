"""The monthly letter. Every number comes from the record; the model writes one prose section. A
draft sits in drafts/ until a person approves it, and only then is it moved to reports/letters/.

Private, like everything under reports/: a veto line can name a stock and a weight. It is not for
sharing as it stands (CLAUDE.md rule 6)."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from efc import DISCLAIMER, audit
from efc.config import ROOT, get_settings
from efc.interfaces import queries
from efc.research.reports import CHECK, TODO, _split, _write, prose_section
from efc.views.scorecard import resolve_views

DRAFTS = ROOT / "drafts"


def _pct(x: float) -> str:
    return f"{x:+.1%}"


def _month(month: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    start = pd.Timestamp(datetime.strptime(month, "%Y%m"))
    return start, start + pd.offsets.MonthEnd(0)


def letter_facts(con, month: str) -> dict:
    """The month in plain numbers, written as they will appear."""
    start, end = _month(month)
    nav = queries.nav_index(con)
    nav = nav[nav.index <= end] if len(nav) else nav
    if len(nav) < 2 or nav.index[-1] < start:
        raise ValueError(f"no book had traded by the end of {month}")
    before = nav[nav.index < start]
    first = before.iloc[-1] if len(before) else nav.iloc[0]
    month_ret = nav.iloc[-1] / first - 1
    since = queries.since_start(nav)
    books = {}
    for b in nav.columns:
        books[b] = {
            "name": queries.BOOK_NAMES[b],
            "month": _pct(month_ret[b]),
            "since_start": _pct(since.loc[b, "return"]),
            "worst_fall": f"{since.loc[b, 'worst_fall']:.1%}",
        }
        if b != "A":
            books[b]["gap_to_index_this_month"] = _pct(month_ret[b] - month_ret["A"])
    c = queries.committee(con)
    if len(c):
        days = pd.to_datetime(c["date"])
        c = c[(days >= start) & (days <= end)]
    decisions = (
        {
            b: {
                "decisions": len(g),
                "traded": int((g["outcome"] == "traded").sum()),
                "held or vetoed": [
                    f"{r.date}: {r.outcome}, {r.why}"
                    for r in g.itertuples()
                    if r.outcome != "traded"
                ],
            }
            for b, g in c.groupby("book")
        }
        if len(c)
        else {}
    )
    cost = con.execute(
        "select t.book, sum(t.cost_inr / n.nav_inr), count(*) from trades t join nav n "
        "on n.book = t.book and n.date = t.fill_date where t.fill_date between ? and ? group by 1",
        [start.date(), end.date()],
    ).fetchall()
    for b, share, n in cost:
        decisions.setdefault(b, {})["trading_cost_share_of_fund"] = f"{share:.2%}"
        decisions[b]["trades"] = n
    v = queries.stored_views(con)
    new = (
        v[
            (pd.to_datetime(v["as_of"]) >= start)
            & (pd.to_datetime(v["as_of"]) <= end + pd.Timedelta(days=1))
        ]
        if len(v)
        else v
    )
    done = resolve_views(con, end.date())
    if len(done):
        done = done[(pd.to_datetime(done["end"]) >= start) & (pd.to_datetime(done["end"]) <= end)]
    scored = done[done["realised"].notna()] if len(done) else done
    views = {
        "entered": {k: int(n) for k, n in new["source_type"].value_counts().items()}
        if len(new)
        else {},
        "finished_and_scored": len(scored),
        "right": int(scored["hit"].sum()) if len(scored) else 0,
    }
    days_live = (nav.index[-1] - nav.index[0]).days
    return {
        "month": f"{start:%B %Y}",
        "prices_to": f"{nav.index[-1]:%d %B %Y}",
        "days_live": days_live,
        "books": books,
        "decisions": decisions,
        "views": views,
        "caveats": [
            "The index leaves out dividends until a total-return file is loaded.",
            "A record this short says nothing about skill: luck dominates for years.",
        ],
    }


def draft_letter(con, month: str, out_dir: Path | None = None, force: bool = False) -> Path:
    """drafts/letter_<yyyymm>.md, for a person to read, edit and approve."""
    f = letter_facts(con, month)
    prose = prose_section("letter", f)
    L = [
        f"> {DISCLAIMER}",
        "",
        f"# Letter, {f['month']}",
        "",
        prose,
        "",
        "## Returns after costs",
        "| Book | Driven by | This month | Gap to index | Since start | Worst fall |",
        "|---|---|---|---|---|---|",
    ]
    for b, d in f["books"].items():
        gap = d.get("gap_to_index_this_month", "")
        L.append(
            f"| {b} | {d['name']} | {d['month']} | {gap} | {d['since_start']} | {d['worst_fall']} |"
        )
    L += ["", "## Decisions"]
    for b, d in f["decisions"].items():
        line = f"- Book {b}: {d.get('decisions', 0)} decisions, {d.get('traded', 0)} traded"
        if "trades" in d:
            line += f"; {d['trades']} fills costing {d['trading_cost_share_of_fund']} of the fund"
        L.append(line + ".")
        L += [f"  - {x}" for x in d.get("held or vetoed", [])]
    if not f["decisions"]:
        L.append("None this month.")
    w = f["views"]
    entered = ", ".join(f"{n} {k}" for k, n in w["entered"].items()) or "none"
    L += [
        "",
        "## Views",
        f"Entered this month: {entered}. Finished and scored: {w['finished_and_scored']}, "
        f"of which right: {w['right']}.",
        "",
        "## Caveats",
        *[f"- {c}" for c in f["caveats"]],
        "",
        "---",
        "",
        DISCLAIMER,
        "",
    ]
    p = Path(out_dir or DRAFTS) / f"letter_{month}.md"
    if p.exists() and not force:
        raise ValueError(f"{p} exists and may hold your edits: pass force=True to replace it")
    p.parent.mkdir(parents=True, exist_ok=True)
    head = {
        "status": "draft",
        "private": True,
        "month": month,
        "drafted_at": datetime.now().isoformat(timespec="seconds"),
    }
    _write(p, head, "\n".join(L))
    return p


def approve_letter(
    con, month: str, by: str, drafts: Path | None = None, out_dir: Path | None = None
) -> Path:
    """Move an edited draft to reports/letters/ and record who approved it and when."""
    s = get_settings()
    src = Path(drafts or DRAFTS) / f"letter_{month}.md"
    if not src.exists():
        raise FileNotFoundError(f"no draft at {src}: run `uv run efc letter draft {month}` first")
    head, body = _split(src)
    if CHECK in body or TODO in body:
        raise ValueError(f"{src} is unfinished: resolve every {CHECK} and {TODO} first")
    dst = Path(out_dir or s.path(s.reports_dir)) / "letters" / src.name
    if dst.exists():
        raise ValueError(f"{dst} is already approved")
    now = datetime.now().isoformat(timespec="seconds")
    dst.parent.mkdir(parents=True, exist_ok=True)
    _write(dst, head | {"status": "approved", "approved_by": by, "approved_at": now}, body)
    src.unlink()
    audit.log(
        con,
        "letter_approved",
        _month(month)[1].date(),
        {"month": month},
        {"by": by, "path": str(dst)},
        "ok",
    )
    return dst
