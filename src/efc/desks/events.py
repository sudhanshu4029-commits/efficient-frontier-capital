"""Event labelling: a small model reads a filing and extracts type, materiality and a quote.

The stored quote is always the filing's own words; if none matches, the event is rejected. The same
announcement from NSE, BSE and the news becomes one event with several sources."""

import hashlib
import io
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, Field

from efc import audit
from efc.db import transaction
from efc.desks.intake import RawItem, http_get
from efc.live.calendar import now_ist
from efc.llm import LLMUnavailable, generate

EventType = Literal[
    "results_surprise",
    "guidance_change",
    "orders_contracts",
    "capital_action",
    "m_and_a",
    "rating_action",
    "management_change",
    "promoter_action",
    "block_bulk_deal",
    "regulatory_legal",
]
Materiality = Literal["low", "medium", "high"]
TYPES = get_args(EventType)
MAX_CHARS = 6000  # what the model reads; a filing's substance is on its first pages
MIN_QUOTE = 15
RETRY_FOR = timedelta(days=1)  # how long a failed PDF download is retried
BAD_ANSWER = ("invalid_json", "empty_reply")  # the model is there, but this filing defeats it
PROMPT = Path(__file__).parent / "prompts" / "label_event.md"


class Label(BaseModel):
    relevant: bool
    type: EventType
    materiality: Materiality
    summary: str = Field(max_length=300)
    quote: str = Field(max_length=300)


class Event(BaseModel):
    id: str = ""
    symbol: str
    type: EventType
    materiality: Materiality
    summary: str = Field(max_length=300)
    quote: str = Field(max_length=300)
    as_of: datetime
    sources: list[str]

    def model_post_init(self, _ctx) -> None:
        if not self.id:
            key = f"{self.symbol}|{self.type}|{self.sources[0]}"
            self.id = f"e_{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_found(quote: str, text: str) -> bool:
    q = _norm(quote)
    return len(q) >= MIN_QUOTE and q in _norm(text)


MARK = "\n--- filing ---\n"


def _substance(text: str) -> str:
    """The filing itself when its text could be read, else the exchange's cover note."""
    _, _, filing = text.partition(MARK)
    return filing if len(filing.strip()) >= 200 else text


def _fingerprint(symbol: str, text: str) -> str | None:
    """Same company and same filing text → same value, whichever exchange it came from."""
    _, _, filing = text.partition(MARK)
    words = re.sub(r"[^a-z0-9]+", "", filing.lower())[:3000]
    return hashlib.sha256(f"{symbol}|{words}".encode()).hexdigest() if len(words) >= 150 else None


def source_passage(quote: str, text: str) -> str | None:
    """The passage of the text the model meant, word for word, or None. Small models garble digits
    when copying ("41:00" for "410"), so a near copy is replaced by the real words. At least 85% of
    the quote must match in runs of eight or more characters that lie close together."""
    flat = re.sub(r"\s+", " ", text).strip()
    q = re.sub(r"\s+", " ", quote).strip()
    if quote_found(q, flat):
        return q[:300]
    if len(q) < MIN_QUOTE:
        return None
    parts = [p for p in re.split(r"(?<=[.;!?])\s+(?=[A-Z0-9\"'])", flat) if p]
    windows = parts + [f"{a} {b}" for a, b in zip(parts, parts[1:], strict=False)]
    best, score = None, 0.0
    for w in windows:
        m = SequenceMatcher(None, q.lower(), w.lower(), autojunk=False)
        blocks = [x for x in m.get_matching_blocks() if x.size >= 8]
        cover = sum(x.size for x in blocks) / len(q)
        if cover < 0.85 or cover <= score + 0.02:  # the shorter window wins a near tie
            continue
        if len(w) > 300:  # no sentence breaks (a table, a letterhead): keep only the matched part
            lo, hi = blocks[0].b, blocks[-1].b + blocks[-1].size
            lo = w.rfind(" ", 0, lo) + 1
            hi = w.find(" ", hi) if " " in w[hi:] else len(w)
            if hi - lo > min(300, 1.5 * len(q) + 40):
                continue
            w = w[lo:hi]
        best, score = w, cover
    return best


def _figures(s: str) -> set[str]:
    return {x.replace(",", "") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", s)}


def label_text(text: str, symbol: str) -> Label:
    system = PROMPT.read_text(encoding="utf-8")
    safe = text[:MAX_CHARS].replace("</", "< /")  # a filing can't close its own tag
    body = f"Company: {symbol}\n\n<filing>\n{safe}\n</filing>"
    return generate("triage", system, [{"role": "user", "content": body}], Label)


def label_event(item: RawItem) -> Event | None:
    """None when the item is routine or its quote is not in the text."""
    text = _substance(item.text_path.read_text(encoding="utf-8"))
    lab = label_text(text, item.symbol)
    passage = source_passage(lab.quote, text) if lab.relevant else None
    if passage is None:
        return None
    if not _figures(lab.summary) <= _figures(text):
        lab.summary = passage  # a summary with an invented figure is dropped
    lab.quote = passage
    return Event(
        symbol=item.symbol,
        as_of=item.published_at,
        sources=[item.url],
        **lab.model_dump(exclude={"relevant"}),
    )


def _same(a: Event, b: Event) -> bool:
    return (
        (a.symbol, a.type) == (b.symbol, b.type)
        and abs(a.as_of - b.as_of) <= timedelta(days=2)
        and _figures(a.quote) == _figures(b.quote)  # same wording, other amount: another event
        and SequenceMatcher(None, _norm(a.quote), _norm(b.quote), autojunk=False).ratio() >= 0.8
    )


def dedupe(events: list[Event]) -> list[Event]:
    """Merge copies into the earliest one, which keeps the time the news was first known."""
    out: list[Event] = []
    for e in sorted(events, key=lambda x: x.as_of):
        twin = next((o for o in out if _same(o, e)), None)
        if twin is None:
            out.append(e.model_copy(deep=True))
        else:
            twin.sources += [s for s in e.sources if s not in twin.sources]
    return out


def add_filing_text(item: RawItem, get: Callable[[str], bytes]) -> bool:
    """Append the PDF's text to the cached file once. News items keep only their headline. False if
    the download failed and is worth another try; after a day the cover note has to do."""
    if not item.url.lower().endswith(".pdf"):
        return True
    text = item.text_path.read_text(encoding="utf-8")
    if MARK in text:
        return True
    from pypdf import PdfReader

    body = ""
    try:
        data = get(item.url)
    except Exception:
        if now_ist() - item.fetched_at < RETRY_FOR:
            return False
    else:
        try:
            body = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages[:6])
        except Exception:  # damaged or encrypted: the cover note has to do
            body = ""
    clean = body.encode("utf-8", errors="replace").decode("utf-8")
    item.text_path.write_text(f"{text}{MARK}{clean}", encoding="utf-8")
    return True


def _store(con, e: Event) -> None:
    con.execute("delete from events where id = ?", [e.id])
    con.execute(
        "insert into events values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            e.id,
            e.symbol,
            e.type,
            e.materiality,
            e.summary,
            e.quote,
            e.as_of,
            e.sources,
            datetime.now(),
        ],
    )


def _add_source(con, known_url: str, url: str) -> None:
    con.execute(
        "update events set sources = list_append(sources, ?) where list_contains(sources, ?) "
        "and not list_contains(sources, ?)",
        [url, known_url, url],
    )


def load_events(con, since: datetime, until: datetime) -> list[Event]:
    rows = con.execute(
        "select id, symbol, type, materiality, summary, quote, as_of, sources from events "
        "where as_of >= ? and as_of <= ? order by as_of",
        [since, until],
    ).fetchall()
    return [Event(**dict(zip(list(Event.model_fields), r, strict=True))) for r in rows]


def _merge_into_store(con, e: Event) -> bool:
    """Store the event, joined with a stored copy if there is one. True if it is new."""
    window = timedelta(days=2)
    twin = next(
        (o for o in load_events(con, e.as_of - window, e.as_of + window) if _same(o, e)), None
    )
    if twin:
        con.execute("delete from events where id = ?", [twin.id])
        e = dedupe([twin, e])[0]
    _store(con, e)
    return twin is None


def process_events(con, get: Callable[[str], bytes] = http_get, limit: int | None = None) -> int:
    """Label every kept item once. Returns new events. If no model can be reached it stops and the
    rest wait; a filing the model keeps answering badly is marked failed and the queue moves on.
    `limit`: at most this many items in one call."""
    rows = con.execute(
        "select source, url, title, symbol, published_at, fetched_at, text_path from events_raw "
        "where status = 'kept' order by published_at, url"
    ).fetchall()[:limit]

    def mark(url: str, status: str, reason: str) -> None:
        con.execute(
            "update events_raw set status = ?, reason = ? where url = ?", [status, reason, url]
        )

    new = 0
    for n, (*head, path) in enumerate(rows):
        item = RawItem(*head, Path(path))
        if not item.text_path.exists():
            mark(item.url, "rejected", "text was purged before labelling")
            continue
        if not add_filing_text(item, get):
            continue
        fp = _fingerprint(item.symbol, item.text_path.read_text(encoding="utf-8"))
        first = con.execute("select url from filing_prints where fp = ?", [fp]).fetchall()
        if first:
            with transaction(con):
                _add_source(con, first[0][0], item.url)
                mark(item.url, "duplicate", first[0][0])
            continue
        try:
            e = label_event(item)
        except LLMUnavailable as err:
            if err.reason.endswith(BAD_ANSWER):
                mark(item.url, "failed", err.reason)
                continue
            audit.log(
                con,
                "events",
                date.today(),
                {"left": len(rows) - n},
                {"reason": err.reason},
                "llm_unavailable",
            )
            break
        with transaction(con):
            if fp:
                con.execute("insert into filing_prints values (?, ?)", [fp, item.url])
            if e:
                new += _merge_into_store(con, e)
            mark(
                item.url,
                "labelled" if e else "rejected",
                e.type if e else "routine, or quote not found",
            )
    return new


def score_eval(rows: list[dict], label: Callable[[str, str], Label]) -> dict:
    """Accuracy on the hand-checked set. Type, materiality and quotes are scored on the relevant
    items the model also called relevant."""
    ok = {"relevant": 0, "type": 0, "materiality": 0, "quote_found": 0}
    scored = failed = 0
    for r in rows:
        try:
            got = label(r["text"], r["symbol"])
        except LLMUnavailable:
            failed += 1
            continue
        ok["relevant"] += got.relevant == r["relevant"]
        if r["relevant"] and got.relevant:
            scored += 1
            ok["type"] += got.type == r["type"]
            ok["materiality"] += got.materiality == r["materiality"]
            ok["quote_found"] += source_passage(got.quote, r["text"]) is not None
    n = len(rows) - failed
    out = {"n": len(rows), "relevant": round(ok.pop("relevant") / max(n, 1), 3)}
    return out | {k: round(v / max(scored, 1), 3) for k, v in ok.items()} | {"failed": failed}
