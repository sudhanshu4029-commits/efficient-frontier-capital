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
            rf"\b\d{{1,2}}(?:st|nd|rd|th)?[ -]{_MONTH},?[ -]{_YEAR}\b",
            rf"\b{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? {_YEAR}\b",
            rf"\b{_MONTH}[ ,'’-]{{1,2}}(?:{_YEAR}|\d\d)\b(?!,?\d)",
            rf"\b{_YEAR}-\d\d-\d\d\b",
            r"\b\d{1,2}[/.]\d{1,2}[/.](?:19|20)?\d\d\b",
            rf"\b(?:[QH][1-4][ -]?)?(?:FY|CY)[ '’-]?(?:{_YEAR}|\d\d)(?:-\d\d)?\b",
            rf"(?<![\d,.]){_YEAR}(?:[-–/]\d\d(?:\d\d)?)?(?![\d]|[,.]\d)",
        ]
    ),
    re.I,
)


def _name_pattern(company: str) -> str:
    """Full company name with & or 'and', with or without Ltd / Limited."""
    words = [re.escape(w) for w in normal_name(company).split()]
    body = r"[\s.,]+".join("(?:and|&)" if w == "and" else w for w in words)
    return rf"(?<!\w){body}(?:[\s,]+(?:limited|ltd\.?))?(?!\w)"


def build_mapping(
    text: str, names: dict[str, str], aliases: dict[str, list[str]] | None = None
) -> dict[str, str]:
    """names: symbol → company. Every symbol found gets the bare token CO_n."""
    mapping: dict[str, str] = {}
    n = 0
    for sym, company in names.items():
        first = normal_name(company).split()[0]
        loose = [first] if len(first) > 4 else []  # "Infosys" for Infosys Ltd.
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
    for k, d in enumerate(dict.fromkeys(m.group(0) for m in DATES.finditer(text)), start=1):
        mapping.setdefault(d, f"D_{k}")
    return mapping


def mask(text: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return text
    keys = sorted(mapping, key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)")
    return pattern.sub(lambda m: mapping[m.group(0)], text)


def unmask(text: str, mapping: dict[str, str]) -> str:
    back = {v: k for k, v in mapping.items()}
    return re.sub(
        r"\b(?:CO_\d+(?:_\d+)?|D_\d+)\b", lambda m: back.get(m.group(0), m.group(0)), text
    )
