"""Event intake from public feeds: NSE and BSE announcement RSS, and news headlines.

Only Nifty 100 companies are kept. The database stores a title of at most 300 characters and the
link; any longer text lives under data/tmp/ and is purged after 30 days."""

import hashlib
import html
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

import feedparser
import pandas as pd
import yaml

from efc import audit
from efc.config import CONFIG_DIR, get_settings
from efc.data.universe import normal_name, resolve
from efc.live.calendar import IST, now_ist

NSE_URL = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
BSE_URL = "https://www.bseindia.com/data/xml/announcements.xml"
PAUSE_S = 2.0  # between requests


@dataclass(frozen=True)
class RawItem:
    source: str
    url: str
    title: str
    symbol: str | None
    published_at: datetime
    fetched_at: datetime
    text_path: Path | None = None
    text: str = ""  # in memory only; written to text_path


class IntakeSource(Protocol):
    name: str

    def fetch(self, since: datetime) -> list[RawItem]: ...


def http_get(url: str) -> bytes:
    import httpx

    time.sleep(PAUSE_S)
    r = httpx.get(
        url,
        timeout=90,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; personal research reader)"},
    )
    r.raise_for_status()
    return r.content


def _time(text: str) -> datetime:
    """Feed timestamp → naive IST. A time without a zone is already IST."""
    t = pd.Timestamp(text)
    return (t.tz_convert(IST).tz_localize(None) if t.tzinfo else t).to_pydatetime()


class _Feed:
    name, url, page = "", "", ""

    def __init__(self, get: Callable[[str], bytes] = http_get):
        self.get = get

    def _items(self, url: str, since: datetime, source: str) -> list[RawItem]:
        parsed = feedparser.parse(self.get(url))
        if parsed.bozo and not parsed.entries:
            raise ValueError(f"unreadable feed: {parsed.bozo_exception}")
        out = []
        for e in parsed.entries:
            when = _time(e.published)
            if when >= since:
                title, text = self._title(e), f"{e.title}\n{e.get('description', '')}"
                symbol, link = self._symbol_hint(e), self._link(e, when)
                out.append(RawItem(source, link, title[:300], symbol, when, now_ist(), None, text))
        return out

    def fetch(self, since: datetime) -> list[RawItem]:
        return self._items(self.url, since, self.name)

    def _title(self, e) -> str:
        desc, _, subject = e.get("description", "").partition("|SUBJECT:")
        lead = f"{subject.strip()}: " if subject else ""
        return html.unescape(f"{e.title} | {lead}{desc.strip()}")

    def _symbol_hint(self, e) -> str | None:
        return None

    def _link(self, e, when: datetime) -> str:
        """Some notices have no attachment. They get the exchange's own page plus a unique mark."""
        link = e.get("link") or ""
        if link.startswith(("http://", "https://")):
            return link
        mark = hashlib.sha256(f"{e.title}{e.get('description', '')}".encode()).hexdigest()[:10]
        return f"{self.page}#{when:%Y%m%dT%H%M%S}-{mark}"


class NSEAnnouncements(_Feed):
    name, url = "nse", NSE_URL
    page = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"

    def _symbol_hint(self, e) -> str | None:
        m = re.search(r"/corporate/([A-Z0-9&-]+)_", (e.get("link") or "").replace("%26", "&"))
        return m.group(1) if m else None


class BSEAnnouncements(_Feed):
    name, url = "bse", BSE_URL
    page = "https://www.bseindia.com/corporates/ann.html"


class RssNews(_Feed):
    """Headlines and links only; the article text is never stored."""

    name, page = "news", "https://news.invalid/"

    def __init__(self, get=http_get, feeds: dict | None = None, aliases: dict | None = None):
        super().__init__(get)
        cfg = yaml.safe_load((CONFIG_DIR / "feeds.yaml").read_text(encoding="utf-8"))
        self.feeds = cfg["news"] if feeds is None else feeds
        self.aliases = cfg["aliases"] if aliases is None else aliases

    def fetch(self, since: datetime) -> list[RawItem]:
        out = []
        for label, url in self.feeds.items():
            out += [replace(i, text=i.title) for i in self._items(url, since, f"news:{label}")]
        return out

    def _title(self, e) -> str:
        return html.unescape(e.title)

    def _symbol_hint(self, e) -> str | None:
        hits = [
            s
            for s, names in self.aliases.items()
            if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", e.title) for n in names)
        ]
        return hits[0] if len(hits) == 1 else None


def _symbol(item: RawItem, names: dict[str, str], members: set[str], con) -> str | None:
    if item.symbol:
        s = resolve(item.symbol, item.published_at.date(), con)
        if s in members:
            return s
    if item.source.startswith("news"):
        head = f" {normal_name(item.title)} "
        hits = {s for n, s in names.items() if len(n) > 4 and f" {n} " in head}
        return hits.pop() if len(hits) == 1 else None
    return names.get(normal_name(item.title.split(" | ")[0]))


def tmp_dir() -> Path:
    s = get_settings()
    return s.path(s.raw_dir).parent / "tmp"


def intake(
    con, sources: list[IntakeSource], since: datetime, tmp: Path | None = None
) -> list[RawItem]:
    """Store items not seen before and return them. A failing source is logged and skipped."""
    tmp = tmp or tmp_dir()
    rows = con.execute("select symbol, company from universe").fetchall()
    names, members = {normal_name(c): s for s, c in rows}, {s for s, _ in rows}
    seen = {r[0] for r in con.execute("select url from events_raw").fetchall()}
    new: list[RawItem] = []
    for src in sources:
        try:
            items = src.fetch(since)
        except Exception as e:  # blocked, down or malformed: the other sources still run
            detail = {"source": src.name, "error": f"{type(e).__name__}: {e}"[:300]}
            audit.log(con, "intake", date.today(), detail, {}, "source_failed")
            continue
        kept = 0
        for i in items:
            sym = _symbol(i, names, members, con)
            if sym is None or i.url in seen:
                continue
            seen.add(i.url)
            p = tmp / "events" / f"{hashlib.sha256(i.url.encode()).hexdigest()[:20]}.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(i.text, encoding="utf-8")
            item = replace(i, symbol=sym, text_path=p)
            con.execute(
                "insert into events_raw values (?, ?, ?, ?, ?, ?, ?, 'new', NULL)",
                [i.url, i.source, i.title, sym, i.published_at, i.fetched_at, str(p)],
            )
            new.append(item)
            kept += 1
        counts = {"items": len(items), "new": kept}
        audit.log(con, "intake", date.today(), {"source": src.name}, counts, "ok")
    return new


def purge_tmp(tmp: Path | None = None, days: int = 30) -> int:
    cutoff = (datetime.now() - timedelta(days=days)).timestamp()
    old = [p for p in (tmp or tmp_dir()).rglob("*") if p.is_file() and p.stat().st_mtime < cutoff]
    for p in old:
        p.unlink()
    return len(old)
