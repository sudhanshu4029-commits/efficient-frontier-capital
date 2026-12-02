"""Investment committee memo: a facts table from the record, and a short summary in prose."""

import json
from datetime import date
from pathlib import Path

from efc import DISCLAIMER
from efc.config import get_settings
from efc.research.reports import prose_section
from efc.risk.monitor import monitor

TOP = 5


def _steps(con, day: date, step: str) -> dict[str, dict]:
    rows = con.execute(
        "select book, payload, status from cycle_steps where cycle_date = ? and step = ?",
        [day, step],
    ).fetchall()
    return {b: json.loads(p) | {"_status": s} for b, p, s in rows}


def _against(v: dict, challenges: dict[str, str]) -> str:
    said = challenges.get(v["id"]) or challenges.get(v.get("supersedes") or "")
    if said:
        return said
    return {
        "quant": "none: it is a rule, not an opinion",
        "ai": "not challenged: the devil's advocate was not available",
        "human": "not requested",
    }[v["source_type"]]


def _facts(con, day: date) -> dict:
    built, trade = _steps(con, day, "CONSTRUCT"), _steps(con, day, "TRADE")
    challenges = dict(
        con.execute("select view_id, strength || ': ' || counter_case from challenges").fetchall()
    )
    missing = con.execute(
        "select count(*) from audit_log where cycle_date = ? and status = 'llm_unavailable'", [day]
    ).fetchall()[0][0]
    books = {}
    for b, d in sorted(built.items()):
        t = trade.get(b, {"outcome": "not finished", "vetoes": []})
        vetoed = t["outcome"] == "vetoed"
        big = sorted(d["target"].items(), key=lambda x: -x[1])[:TOP]
        books[b] = {
            "status": t["outcome"],
            "names": t.get("names", 0),
            "largest": {} if vetoed else {k: f"{v:.1%}" for k, v in big},
            "notes": d["relaxations"],
            "vetoes": t["vetoes"],
            "vetoed_target": d["target"] if vetoed else {},
            "views": [
                {
                    "by": v["analyst"],
                    "long": v["long"],
                    "short": v["short"],
                    "expected": f"{v['q']:.1%} over {v['horizon_months']} months",
                    "confidence": f"{v['confidence']:.0%}",
                    "why": v["rationale"],
                    "source": v["sources"][0]["url"] if v["sources"] else "price history",
                    "counter_case": _against(v, challenges),
                }
                for v in d["views"]
            ],
        }
    ai = "not available for part of this cycle" if missing else "available"
    return {"ai_desks": ai, "books": books}


def _risk_rows(con, day: date, books) -> list[str]:
    out = []
    for b in books:
        r = monitor(con, b, day)
        if r:
            worst = min(r.stress, key=r.stress.get)
            flags = "; ".join(r.breaches) or "none"
            out.append(
                f"| {b} | {r.var_h:.1%} | {r.var_p:.1%} | {r.drawdown:.1%} | {worst} "
                f"{r.stress[worst]:.1%} | {flags} |"
            )
    return out


def ic_memo(con, cycle_date: date, out_dir: Path | None = None) -> Path:
    """Private: it names holdings. Written under reports/ (git-ignored)."""
    s = get_settings()
    f = _facts(con, cycle_date)
    prose = prose_section("ic_summary", f)
    L = [
        f"> {DISCLAIMER}",
        "",
        f"# Investment committee, {cycle_date}",
        "",
        f"AI desks: {f['ai_desks']}",
        "",
        prose,
        "",
        "## Decisions",
        "| Book | Outcome | Names | Largest | Limits relaxed, or why it held |",
        "|---|---|---|---|---|",
    ]
    for b, d in f["books"].items():
        big = ", ".join(f"{k} {v}" for k, v in d["largest"].items()) or "unchanged"
        eased = ", ".join(d["notes"]) or "none"
        L.append(f"| {b} | {d['status']} | {d['names']} | {big} | {eased} |")
    L += ["", "## Vetoed trades"]
    for b, d in f["books"].items():
        if d["vetoes"]:
            L += [
                f"Book {b}: {'; '.join(d['vetoes'])}",
                "",
                ", ".join(f"{k} {v:.1%}" for k, v in sorted(d["vetoed_target"].items())),
                "",
            ]
    if not any(d["vetoes"] for d in f["books"].values()):
        L.append("None.")
    L += ["", "## Views used"]
    seen = set()
    for d in f["books"].values():
        for v in d["views"]:
            key = (v["by"], *v["long"], "/", *v["short"])
            if key in seen:
                continue
            seen.add(key)
            side = f"{', '.join(v['long'])}" + (
                f" over {', '.join(v['short'])}" if v["short"] else ""
            )
            L += [
                f"- **{side}** ({v['by']}): {v['expected']}, confidence {v['confidence']}. "
                f"{v['why']}",
                f"  - Source: {v['source']}",
                f"  - Counter-case: {v['counter_case']}",
            ]
    if not seen:
        L.append("None. Every book follows theory.")
    risk = _risk_rows(con, cycle_date, f["books"])
    if risk:
        L += [
            "",
            "## Risk before these trades",
            "| Book | VaR 95% 1m (history) | VaR (normal) | Drawdown | Worst stress | Flags |",
            "|---|---|---|---|---|---|",
            *risk,
        ]
    L += ["", "---", "", DISCLAIMER, ""]
    p = Path(out_dir or s.path(s.reports_dir)) / "ic" / f"{cycle_date}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(L), encoding="utf-8", newline="\n")
    return p
