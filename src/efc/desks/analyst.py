"""Sector analysts: turn recent material events into sourced views in the common schema.

The model cites event ids; sources and quotes are copied from the event store by code, so a view
can't carry a source the model made up. In backtest mode names and dates are masked."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

from efc import audit
from efc.config import CONFIG_DIR
from efc.desks.events import BAD_ANSWER, Event, load_events
from efc.desks.masking import build_mapping, mask, unmask, unmask_symbol
from efc.llm import LLMUnavailable, gateway, generate
from efc.research.thesis import quarterly_measures
from efc.views.checks import HALF_LIFE_DAYS
from efc.views.schema import Source, View

LOOKBACK = timedelta(days=30)
PROMPT = Path(__file__).parent / "prompts" / "analyst.md"


class ViewDraft(BaseModel):
    kind: Literal["absolute", "relative"]
    long: list[str]
    short: list[str] = []
    q: float = Field(ge=-0.5, le=0.5)
    horizon_months: int = Field(ge=1, le=12)
    confidence: float = Field(ge=0, le=1)
    p_hit: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=800)
    event_ids: list[str]


class Drafts(BaseModel):
    views: list[ViewDraft]


def _numbers(con, symbol: str, as_of: datetime) -> dict:
    q = quarterly_measures(con, symbol, as_of.date())
    if q.empty:
        return {}
    last = q.iloc[-1]
    shown = ("ebitda_margin", "pat_margin", "revenue_growth_yoy", "pat_growth_yoy")
    return {k: f"{last[k]:.1%}" for k in shown if last[k] == last[k]}


def _brief(con, events: list[Event], as_of: datetime) -> str:
    out = [
        {
            "company": s,
            "latest_filed_quarter": _numbers(con, s, as_of),
            "events": [
                {
                    "id": e.id,
                    "days_ago": (as_of - e.as_of).days,
                    "type": e.type,
                    "materiality": e.materiality,
                    "summary": e.summary,
                    "quote": e.quote,
                }
                for e in events
                if e.symbol == s
            ],
        }
        for s in sorted({e.symbol for e in events})
    ]
    return json.dumps(out, ensure_ascii=False, indent=1)


def used_urls(con, as_of: datetime) -> set[str]:
    """Sources some AI view already relies on: one event supports one view, once."""
    rows = con.execute("select sources from views where source_type = 'ai' and as_of <= ?", [as_of])
    return {s["url"] for (raw,) in rows.fetchall() for s in json.loads(raw)}


def _to_view(
    d: ViewDraft,
    by_id: dict[str, Event],
    members: set[str],
    used: set[str],
    as_of: datetime,
    **meta,
) -> View | None:
    cited = [by_id[i] for i in dict.fromkeys(d.event_ids) if i in by_id]
    fresh = [e for e in cited if e.sources[0] not in used]
    names = {*d.long, *d.short}
    if not names <= members or not any(e.symbol in names for e in fresh):
        return None
    # Evidence ages from the day it was published, not from the day a desk reads it.
    age_days = (as_of - max(e.as_of for e in fresh)) / timedelta(days=1)
    body = d.model_dump(exclude={"event_ids"})
    body["confidence"] = d.confidence * 0.5 ** (age_days / HALF_LIFE_DAYS)
    try:
        return View(
            **body,
            sources=[
                Source(url=e.sources[0], title=e.summary, quote=e.quote, published_at=e.as_of)
                for e in cited
            ],
            source_type="ai",
            as_of=as_of,
            **meta,
        )
    except ValidationError:
        return None


def analyst_views(
    con, sector: str, as_of: datetime, mode: Literal["live", "backtest"]
) -> list[View]:
    """Proposed views, not yet checked or saved. Empty if nothing is material or no model is up."""
    names = dict(con.execute("select symbol, company from universe").fetchall())
    members = {
        r[0]
        for r in con.execute("select symbol from universe where sector = ?", [sector]).fetchall()
    }
    events = [
        e
        for e in load_events(con, as_of - LOOKBACK, as_of)
        if e.symbol in members and e.materiality != "low"
    ]
    if not events:
        return []
    brief, mapping = _brief(con, events, as_of), {}
    if mode == "backtest":
        feeds = yaml.safe_load((CONFIG_DIR / "feeds.yaml").read_text(encoding="utf-8"))
        hide = {
            k: [*feeds["aliases"].get(k, []), *feeds["mask_aliases"].get(k, [])]
            for k in {*feeds["aliases"], *feeds["mask_aliases"]}
        }
        mapping = build_mapping(brief, names, hide)
        brief = mask(brief, mapping)
    ask = [{"role": "user", "content": f"<brief>\n{brief}\n</brief>"}]
    info = {"sector": sector, "mode": mode, "events": len(events)}
    try:
        drafts = generate("analyst", PROMPT.read_text(encoding="utf-8"), ask, Drafts)
    except LLMUnavailable as e:
        status = "bad_answer" if e.reason.endswith(BAD_ANSWER) else "llm_unavailable"
        audit.log(con, "analyst", as_of.date(), info, {"reason": e.reason}, status)
        return []
    used = gateway.last_used()
    by_id, out = {e.id: e for e in events}, []
    spent = used_urls(con, as_of)
    for d in drafts.views:
        if mapping:
            d = d.model_copy(
                update={
                    "long": [unmask_symbol(x, mapping) for x in d.long],
                    "short": [unmask_symbol(x, mapping) for x in d.short],
                    "rationale": unmask(d.rationale, mapping),
                }
            )
        v = _to_view(d, by_id, members, spent, as_of, analyst=f"{sector} analyst", **used)
        if v:
            out.append(v)
            spent |= {s.url for s in v.sources}
    counts = {"drafted": len(drafts.views), "kept": len(out)}
    audit.log(con, "analyst", as_of.date(), info, counts, "ok")
    return out
