import os
from datetime import datetime, timedelta

import pytest

from efc.db import connect
from efc.desks.intake import BSEAnnouncements, NSEAnnouncements, RssNews, intake, purge_tmp

NSE = b"""<rss version="2.0"><channel><title>NSE</title>
<item><title>Tata Consultancy Services Limited</title><link>https://nsearchives.nseindia.com/corporate/TCS_02122026115159_Results.pdf</link>
<description>Tata Consultancy Services Limited has informed the Exchange about results |SUBJECT: Financial Results</description><pubDate>02-Dec-2026 11:52:11</pubDate></item>
<item><title>Housing Development Finance Corporation Limited</title><link>https://nsearchives.nseindia.com/corporate/HDFC_02122026110000_x.pdf</link>
<description>Old symbol |SUBJECT: General Updates</description><pubDate>02-Dec-2026 11:00:00</pubDate></item>
<item><title>Mahindra &amp; Mahindra Limited</title><link>https://nsearchives.nseindia.com/corporate/xyz.pdf</link>
<description>Auto sales |SUBJECT: Monthly Business Updates</description><pubDate>02-Dec-2026 10:00:00</pubDate></item>
<item><title>Noida Toll Bridge Company Limited</title><link>https://nsearchives.nseindia.com/corporate/NOIDATOLL_1.pdf</link>
<description>Not in the index |SUBJECT: General Updates</description><pubDate>02-Dec-2026 11:00:00</pubDate></item>
<item><title>Tata Consultancy Services Limited</title><link>https://nsearchives.nseindia.com/corporate/TCS_old.pdf</link>
<description>Old |SUBJECT: General Updates</description><pubDate>30-Nov-2026 11:00:00</pubDate></item>
</channel></rss>"""
BSE = b"""\xef\xbb\xbf<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>BSE</title>
<item><title>Tata Consultancy Services Ltd (532540)</title><link>https://www.bseindia.com/a.pdf</link><scripcode>532540</scripcode>
<description>Financial results for the quarter</description><pubDate>02-Dec-2026 11:53:00</pubDate></item></channel></rss>"""
NEWS = b"""<rss version="2.0"><channel><title>news</title>
<item><title>TCS wins a large deal in Europe</title><link>https://news.example/1</link><description>Long text</description><pubDate>Wed, 02 Dec 2026 06:00:00 +0000</pubDate></item>
<item><title>Analysts discuss etiquette and itch creams</title><link>https://news.example/2</link><description>x</description><pubDate>Wed, 02 Dec 2026 11:00:00 +0530</pubDate></item>
</channel></rss>"""
SINCE = datetime(2026, 12, 2)


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "i.duckdb")
    for s, n in (("TCS", "Tata Consultancy Services Ltd."), ("M&M", "Mahindra & Mahindra Ltd."), ("ITC", "ITC Ltd."), ("HDFCBANK", "HDFC Bank Ltd.")):
        c.execute("insert into universe values (?, ?, 'X', 'X', now())", [s, n])
    c.execute("insert into symbol_map values ('HDFC', 'HDFCBANK', '2023-07-13', 'merger', now())")
    return c


def _src(cls, body, **kw):
    return cls(get=lambda url: body, **kw)


def test_nse_items_resolve_to_index_symbols(con, tmp_path):
    items = intake(con, [_src(NSEAnnouncements, NSE)], SINCE, tmp_path)
    assert {i.symbol for i in items} == {"TCS", "HDFCBANK", "M&M"}
    tcs = next(i for i in items if i.symbol == "TCS")
    assert tcs.published_at == datetime(2026, 12, 2, 11, 52, 11) and "Financial Results" in tcs.title
    assert tcs.text_path.exists() and tcs.text_path.is_relative_to(tmp_path)


def test_bse_name_match_and_news_headlines(con, tmp_path):
    items = intake(con, [_src(BSEAnnouncements, BSE), _src(RssNews, NEWS, feeds={"n": "u"}, aliases={"TCS": ["TCS"]})], SINCE, tmp_path)
    assert [(i.source, i.symbol) for i in items] == [("bse", "TCS"), ("news:n", "TCS")]
    assert items[1].published_at == datetime(2026, 12, 2, 11, 30)  # UTC → IST
    assert "Long text" not in items[1].title  # headline and link only


def test_split_company_names_are_not_mixed_up(con, tmp_path):
    for sym, n in (("TMCV", "Tata Motors Ltd."), ("TMPV", "Tata Motors Passenger Vehicles Ltd.")):
        con.execute("insert into universe values (?, ?, 'X', 'X', now())", [sym, n])
    body = NEWS.replace(b"TCS wins a large deal in Europe", b"Tata Motors PV raises car prices")
    (i,) = intake(con, [RssNews(get=lambda u: body, feeds={"n": "u"})], SINCE, tmp_path)
    assert i.symbol == "TMPV"


def test_items_without_an_attachment_stay_apart(con, tmp_path):
    item = """<item><title>Tata Consultancy Services Limited</title><link/><description>Note %d |SUBJECT: Updates</description>
<pubDate>02-Dec-2026 1%d:00:00</pubDate></item>"""
    body = f"<rss version='2.0'><channel><title>NSE</title>{item % (1, 1)}{item % (2, 2)}</channel></rss>".encode()
    items = intake(con, [_src(NSEAnnouncements, body)], SINCE, tmp_path)
    assert len({i.url for i in items}) == 2 and all(i.url.startswith("https://www.nseindia.com/") for i in items)
    assert intake(con, [_src(NSEAnnouncements, body)], SINCE, tmp_path) == []


def test_refetch_is_idempotent(con, tmp_path):
    src = [_src(NSEAnnouncements, NSE)]
    assert len(intake(con, src, SINCE, tmp_path)) == 3
    assert intake(con, src, SINCE, tmp_path) == []
    assert con.execute("select count(*) from events_raw").fetchall()[0][0] == 3


def test_a_blocked_source_does_not_stop_the_other(con, tmp_path):
    def blocked(url):
        raise OSError("403")

    items = intake(con, [NSEAnnouncements(get=blocked), _src(BSEAnnouncements, BSE)], SINCE, tmp_path)
    assert [i.source for i in items] == ["bse"]
    assert con.execute("select status from audit_log where step = 'intake'").fetchall() == [("source_failed",), ("ok",)]


def test_database_keeps_no_full_text(con, tmp_path):
    long = NSE.replace(b"about results", b"about results " + b"z" * 5000)
    intake(con, [_src(NSEAnnouncements, long)], SINCE, tmp_path)
    assert con.execute("select max(length(title)) from events_raw").fetchall()[0][0] <= 300


def test_purge_only_old_files(tmp_path):
    old, new = tmp_path / "events" / "old.txt", tmp_path / "events" / "new.txt"
    old.parent.mkdir()
    for f, days in ((old, 31), (new, 29)):
        f.write_text("x")
        t = (datetime.now() - timedelta(days=days)).timestamp()
        os.utime(f, (t, t))
    assert purge_tmp(tmp_path, days=30) == 1
    assert not old.exists() and new.exists()
