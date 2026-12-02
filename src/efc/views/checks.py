"""The gate every view passes before it can move a weight."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from efc.desks.events import quote_found
from efc.views.schema import Source, View

Q_CAP_3M = 0.08
HALF_LIFE_DAYS = 30


@dataclass
class CheckResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    adjusted: View | None = None


def _source_ok(con, s: Source, source_type: str) -> bool:
    if not s.url.startswith(("http://", "https://")):
        return False
    if source_type == "human":  # he read it: the link and his quote are the record
        return True
    for (p,) in con.execute("select text_path from events_raw where url = ?", [s.url]).fetchall():
        if Path(p).exists() and quote_found(s.quote, Path(p).read_text(encoding="utf-8")):
            return True
    # The text is purged after 30 days; an event's quote was checked against it when it was stored.
    kept = con.execute(
        "select quote from events where list_contains(sources, ?)", [s.url]
    ).fetchall()
    return any(quote_found(s.quote, q) for (q,) in kept)


def check_view(con, v: View, decision_ts: datetime) -> CheckResult:
    """Reject, or return the view with q capped and confidence decayed to the decision time."""
    reasons = []
    if v.as_of >= decision_ts:
        reasons.append(f"as_of {v.as_of} is at or after the decision {decision_ts}")
    ends = pd.Timestamp(v.as_of) + pd.DateOffset(months=v.horizon_months)
    if ends <= pd.Timestamp(decision_ts):
        reasons.append("its horizon has ended")
    if v.source_type != "quant":
        reasons += [
            f"quote not found at {s.url}"
            for s in v.sources
            if not _source_ok(con, s, v.source_type)
        ]
    if reasons:
        return CheckResult(False, reasons)
    cap = Q_CAP_3M * v.horizon_months / 3
    age_days = (decision_ts - v.as_of) / timedelta(days=1)
    adjusted = v.model_copy(
        update={
            "q": max(-cap, min(cap, v.q)),
            "confidence": v.confidence * 0.5 ** (age_days / HALF_LIFE_DAYS),
        }
    )
    if adjusted.confidence < 1e-3:
        return CheckResult(False, ["no confidence left"])
    return CheckResult(True, [], adjusted)


def merge_duplicates(views: list[View]) -> list[View]:
    """One view per claim and source type: confidence-weighted q, highest confidence."""
    groups: dict[tuple, list[View]] = {}
    for v in views:
        key = (v.kind, tuple(sorted(v.long)), tuple(sorted(v.short)), v.source_type)
        groups.setdefault(key, []).append(v)
    out = []
    for g in groups.values():
        if len(g) == 1:
            out.append(g[0])
            continue
        top = max(g, key=lambda v: v.confidence)
        total = sum(v.confidence for v in g)
        q = sum(v.q * top.horizon_months / v.horizon_months * v.confidence for v in g) / total
        sources = list({(s.url, s.quote): s for v in g for s in v.sources}.values())
        out.append(top.model_copy(update={"q": q, "sources": sources}))
    return out
