"""Every page renders, on a fund that has not started and on one that has traded."""

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from efc import DISCLAIMER
from efc.cio.cycle import run_cycle
from efc.db import connect
from efc.interfaces import queries, store
from efc.live import alerts
from efc.live.jobs import settle_pending
from efc.views.schema import Source, View
from efc.views.store import save_view
from tests.test_walkforward import build

APP = Path(store.__file__).parent / "app"
PAGES = [APP / "Home.py", *sorted((APP / "pages").glob("*.py"))]
TS = datetime(2020, 12, 30, 19, 0)


def ai_view(**kw):
    src = [Source(url="https://x/1", title="Filing", quote="Margin was raised", published_at=TS - timedelta(days=2))]
    base = dict(kind="absolute", long=["S03"], short=[], q=0.04, confidence=0.5, p_hit=0.6, rationale="Margins are rising", sources=src,
                as_of=TS - timedelta(days=1), source_type="human", analyst="Sudhanshu")
    return View(**(base | kw))


@pytest.fixture(scope="module")
def dbs(tmp_path_factory):
    root = tmp_path_factory.mktemp("app")
    con = build(root / "empty.duckdb")
    con.close()
    con = build(root / "live.duckdb")
    v = ai_view()
    save_view(con, v)
    con.execute("insert into challenges values (?, 'Orders may slow', 'moderate', '[]', now())", [v.id])
    con.execute("insert into audit_log values (now(), 'veto', '2020-12-30', '{}', '{}', 'ok')")
    mp = pytest.MonkeyPatch()
    mp.setattr(alerts, "send", lambda *_: None)
    ticks = iter(TS + timedelta(seconds=i) for i in range(1, 500))
    run_cycle(con, TS.date(), ("B", "C", "H"), clock=lambda: next(ticks), holidays={date(2020, 12, 25)}, snap_dir=root / "s", sources=[])
    settle_pending(con)
    mp.undo()
    assert con.execute("select count(*) from nav").fetchall()[0][0] >= 3
    con.close()
    return root


@pytest.fixture(params=["empty", "live"])
def app_db(request, dbs, monkeypatch, tmp_path):
    monkeypatch.setenv("EFC_APP_DB", str(dbs / f"{request.param}.duckdb"))
    monkeypatch.setenv("EFC_REPORTS_DIR", str(tmp_path))
    (tmp_path / "ic").mkdir()
    (tmp_path / "ic" / "2020-12-30.md").write_text("# Investment committee, 2020-12-30\n\nBook B traded.", encoding="utf-8")
    return request.param


def texts(at):
    kinds = (at.markdown, at.caption, at.info, at.warning, at.title, at.header, at.subheader)
    return " ".join(str(e.value) for k in kinds for e in k)


def test_all_pages_are_there():
    assert [p.stem for p in PAGES] == ["Home", "1_Fund", "2_Research", "3_Views_and_Debate", "4_Risk_Room", "5_IC_Archive", "6_Scorecard", "7_Theory_Lab"]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_page_renders_with_the_disclaimer(page, app_db):
    at = AppTest.from_file(str(page), default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    assert DISCLAIMER in texts(at)


def test_views_page_shows_source_and_counter_case(dbs, monkeypatch):
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "live.duckdb"))
    t = texts(AppTest.from_file(str(APP / "pages" / "3_Views_and_Debate.py"), default_timeout=60).run())
    assert "Margin was raised" in t and "https://x/1" in t and "Orders may slow" in t


def test_the_app_connection_cannot_write(dbs, monkeypatch):
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "live.duckdb"))
    con = store.open_read_only(store.current()[0])
    with pytest.raises(Exception, match="read-only"):
        con.execute("delete from views")


def test_app_reads_a_copy_and_keeps_it_when_the_database_is_busy(tmp_path, monkeypatch):
    live = tmp_path / "efc.duckdb"
    connect(live).close()
    monkeypatch.delenv("EFC_APP_DB", raising=False)
    monkeypatch.setenv("EFC_DB_PATH", str(live))
    first, _ = store.current()
    assert first != live and first.exists()

    def busy(*a, **k):
        raise RuntimeError("database in use by another process")

    monkeypatch.setattr(store, "write_lock", busy)
    again, note = store.current(refresh=True)
    assert again == first and "busy" in note


def test_the_form_saves_a_view_on_the_live_database(tmp_path, monkeypatch):
    live = tmp_path / "efc.duckdb"
    build(live).close()
    monkeypatch.delenv("EFC_APP_DB", raising=False)
    monkeypatch.setenv("EFC_DB_PATH", str(live))
    raw = {"kind": "absolute", "long": ["S03"], "short": [], "q": 0.03, "horizon_months": 3, "confidence": 0.4, "p_hit": 0.6, "rationale": "r",
           "sources": [{"url": "https://x/9", "title": "t", "quote": "q", "published_at": "2020-12-01T10:00:00"}]}
    vid = store.save_human_view(raw)
    con = connect(live)
    row = con.execute("select id, source_type, status from views").fetchall()
    assert row == [(vid, "human", "active")]
    with pytest.raises(ValueError, match="not in the Nifty 100"):
        con.close()
        store.save_human_view(raw | {"long": ["NOPE"]})


def test_nav_table_starts_every_book_at_100(dbs):
    con = store.open_read_only(dbs / "live.duckdb")
    t = queries.nav_index(con)
    assert set(t.columns) == {"B", "C", "H", "A"} and len(t) >= 1
    assert t["A"].iloc[0] == pytest.approx(100)
