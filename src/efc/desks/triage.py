"""Rules triage: drop routine filings for free, before any model call."""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from efc.config import CONFIG_DIR
from efc.desks.intake import RawItem


@dataclass(frozen=True)
class TriageResult:
    keep: bool
    reason: str


@cache
def _rules() -> list[tuple[str, re.Pattern, re.Pattern | None]]:
    cfg = yaml.safe_load((CONFIG_DIR / "triage.yaml").read_text(encoding="utf-8"))["drop"]
    return [
        (
            name,
            re.compile(r["match"], re.I),
            re.compile(r["unless"], re.I) if "unless" in r else None,
        )
        for name, r in cfg.items()
    ]


def triage(item: RawItem) -> TriageResult:
    if "/xbrl/" in item.url.lower():  # machine-readable twin of a filing that also comes as a PDF
        return TriageResult(False, "xbrl_copy")
    for name, match, unless in _rules():
        if match.search(item.title) and not (unless and unless.search(item.title)):
            return TriageResult(False, name)
    return TriageResult(True, "no drop rule matched")


def run_triage(con) -> list[RawItem]:
    """Judge every new item once, record the outcome, and return the kept ones."""
    rows = con.execute(
        "select source, url, title, symbol, published_at, fetched_at, text_path from events_raw "
        "where status = 'new' order by published_at, url"
    ).fetchall()
    kept = []
    for *head, path in rows:
        item = RawItem(*head, Path(path))
        r = triage(item)
        con.execute(
            "update events_raw set status = ?, reason = ? where url = ?",
            ["kept" if r.keep else "dropped", r.reason, item.url],
        )
        if r.keep:
            kept.append(item)
    return kept
