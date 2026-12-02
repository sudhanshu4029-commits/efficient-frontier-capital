"""Nifty 100 changes read from NSE's index-review press releases (text of the PDFs).

Nifty 100 = Nifty 50 + Nifty Next 50 (CNX Nifty + CNX Nifty Junior before 2015). Each release lists
the companies leaving and joining each index. The Nifty 100's own section is used when there is
one; otherwise the changes of its halves are netted: a move between them changes nothing."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime

_ITEM = r"(?:\(?\s*(?:\d{1,2}|[a-z])\s*[\).]\s*)"
_HALF1 = r"(?:S&P\s+)?(?:CNX\s+)?NIFTY(?:\s*50)?"
_HALF2 = r"(?:CNX\s+)?NIFTY\s+(?:JUNIOR|NEXT\s*50)"
_WHOLE = r"(?:CNX|NIFTY)\s*100"
HEADING = re.compile(
    rf"^\s*{_ITEM}\s*(?P<name>[A-Z][A-Za-z0-9&:.\- ]{{2,60}}?)(?:\s+Index)?\s*:?\s*$", re.M
)
ROW = re.compile(r"^\s*\d{1,3}\s+(?P<name>\S.*?)\s+(?P<symbol>[A-Z0-9][A-Z0-9&\-]{1,14})\s*$", re.M)
SIDE = re.compile(
    r"(?:compan(?:y|ies)|scrips?|stocks?|securit(?:y|ies))\s+(?:is|are|will\s+be)\s+(?:being\s+)?(excluded|included)",
    re.I,
)
EFFECTIVE = re.compile(r"effective\s+(?:from\s+)?([A-Z][a-z]+)\s*(\d{1,2})\s*,\s*(\d{4})")


@dataclass
class Change:
    effective: date | None
    out: dict[str, str] = field(default_factory=dict)  # symbol → company
    into: dict[str, str] = field(default_factory=dict)
    source: str = ""  # "own section" or "halves"


def _sections(text: str) -> dict[str, str]:
    """Heading → the text up to the next heading. The first of two equal headings is kept."""
    heads = list(HEADING.finditer(text))
    ends = [*[h.start() for h in heads[1:]], len(text)][: len(heads)]
    out: dict[str, str] = {}
    for h, end in zip(heads, ends, strict=True):
        name = re.sub(r"\s+", " ", h["name"]).strip().upper().removesuffix(" INDEX")
        out.setdefault(name, text[h.end() : end])
    return out


def _lists(body: str) -> tuple[dict[str, str], dict[str, str]]:
    """(excluded, included) of one section."""
    sides: dict[str, dict[str, str]] = {"excluded": {}, "included": {}}
    marks = list(SIDE.finditer(body))
    ends = [*[m.start() for m in marks[1:]], len(body)][: len(marks)]
    for m, end in zip(marks, ends, strict=True):
        block = body[m.end() : end]
        sides[m[1].lower()] |= {r["symbol"]: r["name"].strip() for r in ROW.finditer(block)}
    return sides["excluded"], sides["included"]


def _find(sections: dict[str, str], pattern: str) -> str | None:
    return next((b for n, b in sections.items() if re.fullmatch(pattern, n, re.I)), None)


def parse_release(text: str) -> Change | None:
    """The Nifty 100 change in one press release, or None if it has none."""
    flat = re.sub(r"\s+", " ", text)
    m = EFFECTIVE.search(flat)
    when = datetime.strptime(f"{m[1]} {m[2]} {m[3]}", "%B %d %Y").date() if m else None
    sections = _sections(text)
    own = _find(sections, _WHOLE)
    if own:
        out, into = _lists(own)
        if out or into:
            return Change(when, out, into, "own section")
    halves = [b for b in (_find(sections, _HALF1), _find(sections, _HALF2)) if b]
    if not halves:
        return None
    out, into = {}, {}
    for b in halves:
        o, i = _lists(b)
        out |= o
        into |= i
    moved = out.keys() & into.keys()
    out = {k: v for k, v in out.items() if k not in moved}
    into = {k: v for k, v in into.items() if k not in moved}
    return Change(when, out, into, "halves") if out or into else None
