"""Hide company names and dates from a model in historical runs, so it can't use what it remembers.

Each company becomes CO_n (other spellings CO_n_2, CO_n_3 ...) and each date D_n. The mapping is
surface text → token, so unmasking restores the exact original."""

import re

from efc.data.universe import normal_name

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_YEAR = r"(?:19|20)\d\d"
DATES = re.compile(
    "|".join(
        [
            rf"\b\d{{1,2}}(?:st|nd|rd|th)?[ -]{_MONTH},?[ -]{_YEAR}(?!\d)",
            rf"\b{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? {_YEAR}(?!\d)",
            rf"\b{_MONTH}[ ,'’-]{{0,2}}(?:{_YEAR}|\d\d)(?![\d%]|[,.]\d)",
            rf"(?<!\d){_YEAR}-\d\d-\d\d(?!\d)",
            r"\b\d{1,2}[/.]\d{1,2}[/.](?:19|20)?\d\d\b",
            rf"(?:\b(?:[QH][1-4]|[1-4][QH]|\d{{1,2}}M)[ -]?|\b)(?:FY|CY|AY)[ '’-]?"
            rf"(?:{_YEAR}|\d\d)(?:-\d\d)?(?!\d)",
            rf"(?<![\d,.]){_YEAR}(?:[-–/]\d\d(?:\d\d)?)?(?!\d|[,.]\d)",
        ]
    ),
    re.I,
)
TOKEN = re.compile(r"\b(?:CO_\d+(?:_\d+)?|GRP_\d+|D_\d+)\b")
# First words that are ordinary language, not a company's name.
COMMON = {
    "power",
    "state",
    "indian",
    "union",
    "general",
    "global",
    "national",
    "united",
    "bharat",
    "hindustan",
    "apollo",
    "eternal",
    "solar",
    "canara",
}


def _name_pattern(company: str) -> str:
    """Full company name with & or 'and', with or without Ltd / Limited."""
    words = [re.escape(w) for w in normal_name(company).split()]
    body = r"[\s.,]+".join("(?:and|&)" if w == "and" else w for w in words)
    return rf"(?<!\w){body}(?:[\s,]+(?:limited|ltd\.?))?(?!\w)"


def build_mapping(
    text: str, names: dict[str, str], aliases: dict[str, list[str]] | None = None
) -> dict[str, str]:
    """names: symbol → company. Every symbol found gets the bare token CO_n. A first word shared by
    several companies (Adani, Bajaj, Tata) is a group name, GRP_n, never one of the companies."""
    first = {s: normal_name(c).split()[0] for s, c in names.items()}
    shared = {w for w in first.values() if list(first.values()).count(w) > 1} - COMMON
    mapping: dict[str, str] = {}
    n = 0
    for sym, company in names.items():
        own = first[sym]
        loose = [own] if len(own) > 4 and own not in shared | COMMON else []
        parts = [_name_pattern(company)]
        parts += [rf"(?<!\w){re.escape(w)}(?!\w)" for w in (aliases or {}).get(sym, []) + loose]
        forms = {m.group(0) for p in parts for m in re.finditer(p, text, re.I)}
        forms |= {m.group(0) for m in re.finditer(rf"(?<!\w){re.escape(sym)}(?!\w)", text)}
        if not forms:
            continue
        n += 1
        mapping[sym] = f"CO_{n}"
        for k, f in enumerate(sorted(forms - {sym}, key=lambda x: (-len(x), x)), start=2):
            mapping.setdefault(f, f"CO_{n}_{k}")
    groups = {
        m.group(0) for w in shared for m in re.finditer(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I)
    }
    for k, g in enumerate(sorted(groups), start=1):
        mapping.setdefault(g, f"GRP_{k}")
    for k, d in enumerate(dict.fromkeys(m.group(0) for m in DATES.finditer(text)), start=1):
        mapping.setdefault(d, f"D_{k}")
    return mapping


def mask(text: str, mapping: dict[str, str]) -> str:
    """Dates first, by the pattern that found them, then names, longest first."""
    if not mapping:
        return text
    text = DATES.sub(lambda m: mapping.get(m.group(0), "D_0"), text)
    keys = sorted((k for k, v in mapping.items() if not v.startswith("D_")), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)")
    return pattern.sub(lambda m: mapping[m.group(0)], text)


def unmask_symbol(token: str, mapping: dict[str, str]) -> str:
    """CO_3 or any of its other spellings (CO_3_2) → the company's symbol."""
    m = re.fullmatch(r"(CO_\d+)(?:_\d+)?", token.strip())
    back = {v: k for k, v in mapping.items()}
    return back.get(m.group(1), token) if m else token


def unmask(text: str, mapping: dict[str, str]) -> str:
    back = {v: k for k, v in mapping.items()}
    return TOKEN.sub(lambda m: back.get(m.group(0), m.group(0)), text)
