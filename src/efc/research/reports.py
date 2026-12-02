"""Report drafts. Every number is a template variable computed here; the model writes only prose
blocks, and a block containing a number that is not in the facts is rejected.

No report carries a value per share: that stays in the private model workbook."""

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from efc import DISCLAIMER
from efc.llm import LLMUnavailable, generate_text
from efc.research.dcf import dcf_value, latest_annual
from efc.research.model_builder import load_assumptions
from efc.research.thesis import GROWTH, PRIVATE, RATIOS, load_thesis, quarterly_measures

Kind = Literal["initiation", "memo", "preview", "review"]
CHECK, TODO = "[CHECK NUMBERS]", "[WRITE THIS SECTION]"
BLOCKS = {
    "initiation": ["business", "industry", "thesis_narrative", "risks_narrative"],
    "memo": ["thesis_narrative", "risks_narrative"],
    "preview": ["what_to_watch"],
    "review": ["what_changed"],
}
TEMPLATE = {"preview": "earnings_preview", "review": "earnings_review"}
HERE = Path(__file__).parent
PROMPTS = HERE.parent / "desks" / "prompts"
_NUM = re.compile(r"(?<![\w.])([-−]?)(\d[\d,]*(?:\.\d+)?)\s*(%|per\s?cent\b)?", re.I)
_DOWN = re.compile(
    r"\b(fell|fall|falls|fallen|declin\w*|drop\w*|decreas\w*|lower|shrank|shrink\w*|contract\w*|"
    r"down|negative|minus|slip\w*|weaken\w*|loss|below)\b",
    re.I,
)
_WORDS = re.compile(
    r"\b(doubl\w*|tripl\w*|quadrupl\w*|halv\w*|twice|thrice|\w*fold|hundreds?|thousands?|lakhs?|"
    r"(twen|thir|for|fif|six|seven|eigh|nine)ty(-\w+)?|\w+ per\s?cent)\b",
    re.I,
)
_ADVICE = re.compile(
    r"target price|price target|fair value|intrinsic value|\b(up|down)side\b|\brecommend\w*|"
    r"\b(over|under)(weight|valued|perform\w*)\b|\boutperform\w*|\b(buy|sell|hold|accumulate)\b"
    r".{0,12}\b(rating|call|the (stock|shares))\b",
    re.I,
)


def _numbers(text: str) -> list[tuple[str, float, bool, bool, int]]:
    """(as written, size, is percent, is negative, position) for each number in the text."""
    return [
        (m.group(0).strip(), float(m.group(2).replace(",", "")), bool(m.group(3)), bool(m.group(1)),
         m.start())
        for m in _NUM.finditer(text)
    ]


def prose_problems(text: str, facts: dict) -> list[str]:
    """Why a prose block can't be used (empty = fine). Numbers must be in the facts with the same
    unit and sign. Numbers inside quotes don't count as facts: a quote is someone else's claim."""
    own = json.dumps({k: v for k, v in facts.items() if k != "quotes"}, ensure_ascii=False)
    # The hyphens in dates are not minus signs.
    own = re.sub(r"\d{4}-\d\d-\d\d", lambda m: m.group(0).replace("-", " "), own)
    known: dict[tuple[float, bool], set[bool]] = {}
    for _, size, pct, neg, _ in _numbers(own):
        known.setdefault((size, pct), set()).add(neg)
    out = []
    for raw, size, pct, neg, at in _numbers(text):
        signs = known.get((size, pct))
        if signs is None:
            out.append(f"{raw} is not in the facts")
        elif signs == {True} and not neg and not _DOWN.search(text[max(0, at - 60) : at + 40]):
            out.append(f"{raw} is negative in the facts")
        elif neg and True not in signs:
            out.append(f"{raw} is positive in the facts")
    out += [f'"{m.group(0)}" states a number in words' for m in _WORDS.finditer(text)]
    out += [f'"{m.group(0)}" reads as a price view or advice' for m in _ADVICE.finditer(text)]
    return out


def prose_section(block: str, facts: dict) -> str:
    system = (PROMPTS / "report_prose.md").read_text(encoding="utf-8")
    ask = (PROMPTS / f"report_{block}.md").read_text(encoding="utf-8")
    payload = json.dumps(facts, ensure_ascii=False, indent=1)
    messages = [{"role": "user", "content": f"{ask}\n\nFACTS:\n{payload}"}]
    for _ in range(2):
        try:
            text = generate_text("writer", system, messages).strip()
        except LLMUnavailable:
            return TODO
        bad = prose_problems(text, facts)
        if not bad:
            return text
        ask_again = f"Problems: {'; '.join(bad)}. Rewrite the section without them."
        messages = [
            *messages,
            {"role": "assistant", "content": text},
            {"role": "user", "content": ask_again},
        ]
    return CHECK


def _pct(x: float | None) -> str:
    return "n/a" if x is None or x != x else f"{x:.1%}"


def _cr(x: float | None) -> str:
    return "n/a" if x is None or x != x else f"{x:,.0f}"


def _annual_facts(con, symbol: str, as_of: date, root: Path) -> dict:
    fy, x = latest_annual(con, symbol, as_of)
    prev = dict(
        con.execute(
            "select item, value_inr_cr from fin_annual where symbol = ? and fy = ? and as_of <= ?",
            [symbol, fy - 1, as_of],
        ).fetchall()
    )
    r = dcf_value(con, symbol, load_assumptions(con, symbol, as_of, root), as_of)
    growth = x["revenue"] / prev["revenue"] - 1 if prev.get("revenue") else None
    return {
        "fy": f"FY{fy}",
        "revenue_cr": _cr(x["revenue"]),
        "revenue_growth": _pct(growth),
        "ebitda_margin": _pct(x["ebitda"] / x["revenue"]),
        "pat_cr": _cr(x["pat"]),
        "roe": _pct(x["pat"] / x["equity"]),
        "net_debt_cr": _cr(x["net_debt"]),
        "wacc": _pct(r.wacc),
        "beta": f"{r.inputs['beta']:.2f}",
    }


def _quarter_facts(con, symbol: str, as_of: date, root: Path) -> dict:
    q = quarterly_measures(con, symbol, as_of)
    if q.empty:
        return {"quarter": "n/a", "rows": []}
    last, row = q.index[-1], q.iloc[-1]
    prev = q.iloc[-2] if len(q) > 1 else None
    f = root / symbol / "estimates.yaml"
    est = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    mine = {str(k): v for k, v in (est or {}).items()}.get(str(last.date()), {})
    rows = []
    for item in ("revenue", "ebitda", "pat"):
        e = mine.get(item)
        rows.append(
            {
                "item": item,
                "actual_cr": _cr(row[item]),
                "estimate_cr": _cr(e),
                "vs_estimate": _pct(row[item] / e - 1 if e else None),
                "vs_last_quarter": _pct(row[item] / prev[item] - 1 if prev is not None else None),
                "vs_last_year": _pct(row[f"{item}_growth_yoy"]),
            }
        )
    return {
        "quarter": f"quarter to {last:%d %b %Y}",
        "ebitda_margin": _pct(row["ebitda_margin"]),
        "rows": rows,
    }


def _proposed_view(symbol: str, root: Path) -> dict:
    f = root / symbol / "view.yaml"
    v = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    keys = ("q", "confidence", "p_hit", "horizon_months")
    return {k: v.get(k, "to be set by the analyst") for k in keys}


def to_pdf(md_path: Path) -> Path | None:
    """PDF next to the Markdown. WeasyPrint needs Linux libraries, so this works in the container;
    elsewhere it returns None and the Markdown is the report."""
    try:
        import markdown
        from weasyprint import HTML
    except (ImportError, OSError):
        return None
    body = markdown.markdown(_split(md_path)[1], extensions=["tables"])
    css = "body{font-family:sans-serif;font-size:10.5pt}td,th{padding:3px 8px;text-align:left}"
    out = md_path.with_suffix(".pdf")
    HTML(string=f"<meta charset='utf-8'><style>{css}</style>{body}").write_pdf(out)
    return out


def _split(p: Path) -> tuple[dict, str]:
    _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
    return yaml.safe_load(head), body


def _write(p: Path, head: dict, body: str) -> None:
    text = f"---\n{yaml.safe_dump(head, sort_keys=False, allow_unicode=True)}---\n{body}"
    p.write_text(text, encoding="utf-8", newline="\n")


def draft_report(
    con,
    kind: Kind,
    symbol: str,
    as_of: date | None = None,
    root: Path = PRIVATE,
    quotes: list[dict] | None = None,
) -> Path:
    as_of = as_of or date.today()
    p = root / symbol / f"{kind}_{as_of}.md"
    if p.exists() and _split(p)[0].get("status") == "signed_off":
        raise FileExistsError(f"{p} is signed off; a new version needs a new date")
    n = 2
    while p.exists():  # an earlier draft may hold the analyst's edits
        p, n = root / symbol / f"{kind}_{as_of}_v{n}.md", n + 1
    t = load_thesis(symbol, root)
    company = con.execute(
        "select company, sector from universe where symbol = ?", [symbol]
    ).fetchall()
    name, sector = company[0] if company else (symbol, "")
    facts: dict = {"company": name, "symbol": symbol, "sector": sector}
    if kind in ("initiation", "memo"):
        facts["annual"] = _annual_facts(con, symbol, as_of, root)
    if kind != "initiation":
        facts["quarter"] = _quarter_facts(con, symbol, as_of, root)
    facts["thesis"] = t.model_dump(mode="json", exclude={"updated_at", "symbol"})
    for k, m in zip(
        [*facts["thesis"]["kpis"], *facts["thesis"]["kill_criteria"]],
        [*t.kpis, *t.kill_criteria],
        strict=True,
    ):
        if m.item in RATIOS or m.item in GROWTH:
            k["as_percent"] = f"{k.get('threshold', k.get('value')):.1%}"
    facts["quotes"] = [
        {"quote": q["quote"][:300], "source": q.get("source", "")} for q in quotes or []
    ]
    prose = {b: prose_section(b, facts) for b in BLOCKS[kind]}
    env = Environment(
        loader=FileSystemLoader(HERE / "templates"),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    body = env.get_template(f"{TEMPLATE.get(kind, kind)}.md.j2").render(
        disclaimer=DISCLAIMER,
        as_of=as_of,
        f=facts,
        t=t,
        prose=prose,
        view=_proposed_view(symbol, root),
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    _write(p, {"kind": kind, "symbol": symbol, "as_of": str(as_of), "status": "draft"}, body)
    to_pdf(p)
    return p


def signoff(path: Path, by: str) -> None:
    """Lock a finished draft. Refused while a section is missing or has unchecked numbers."""
    head, body = _split(Path(path))
    if CHECK in body or TODO in body:
        raise ValueError(f"{path} is unfinished: resolve every {CHECK} and {TODO} first")
    now = datetime.now().isoformat(timespec="seconds")
    _write(
        Path(path), head | {"status": "signed_off", "signed_off_by": by, "signed_off_at": now}, body
    )
    to_pdf(Path(path))
