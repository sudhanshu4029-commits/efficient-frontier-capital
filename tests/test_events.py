import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from efc.db import connect
from efc.desks.events import (
    TYPES,
    Event,
    dedupe,
    label_event,
    process_events,
    quote_found,
    score_eval,
    source_passage,
)
from efc.desks.intake import RawItem
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider

T = datetime(2026, 12, 2, 12)
TEXT = "Revenue for the quarter rose 12%\n  to Rs 1,200 crore, ahead of\tour guidance."
CFG = {"prompt_version": "p1", "tiers": {"triage": {"provider": "fake", "model": "m", "max_retries": 0}},
       "providers": {"fake": {"default_model": "m"}}}


def _answer(quote="Revenue for the quarter rose 12% to Rs 1,200 crore", **kw):
    return json.dumps({"relevant": True, "type": "results_surprise", "materiality": "high", "summary": "Revenue beat.", "quote": quote} | kw)


@pytest.fixture
def con(tmp_path):
    return connect(tmp_path / "e.duckdb")


@pytest.fixture
def fake(con, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG, providers={"fake": f})
    yield f
    configure(reset=True)


def _item(tmp_path, url="https://n/1", source="nse", when=T, text=TEXT):
    p = tmp_path / f"{abs(hash(url))}.txt"
    p.write_text(text, encoding="utf-8")
    return RawItem(source, url, "TCS | Financial Results", "TCS", when, when, p)


def test_valid_label_becomes_an_event(fake, tmp_path):
    fake.script([_answer()])
    e = label_event(_item(tmp_path))
    assert (e.symbol, e.type, e.materiality, e.as_of, e.sources) == ("TCS", "results_surprise", "high", T, ["https://n/1"])


def test_fabricated_quote_is_rejected(fake, tmp_path):
    fake.script([_answer(quote="Profit tripled on record margins")])
    assert label_event(_item(tmp_path)) is None


def test_irrelevant_item_gives_no_event(fake, tmp_path):
    fake.script([_answer(relevant=False)])
    assert label_event(_item(tmp_path)) is None


def test_quote_found_ignores_case_and_spacing_only():
    assert quote_found("REVENUE for the quarter  rose 12% to Rs 1,200 crore", TEXT)
    assert not quote_found("Revenue for the quarter rose 21% to Rs 1,200 crore", TEXT)
    assert not quote_found("  ", TEXT) and not quote_found("rose", TEXT)  # too short to prove anything


def _event(url, when=T, quote="Revenue for the quarter rose 12% to Rs 1,200 crore", **kw):
    return Event(**({"symbol": "TCS", "type": "results_surprise", "materiality": "high", "summary": "s", "quote": quote,
                     "as_of": when, "sources": [url]} | kw))


def test_nse_and_bse_copies_merge():
    out = dedupe([_event("bse", T + timedelta(minutes=3)), _event("nse")])
    assert len(out) == 1 and out[0].sources == ["nse", "bse"] and out[0].as_of == T  # first time it was known


@pytest.mark.parametrize("other", [{"symbol": "INFY"}, {"type": "guidance_change"}, {"when": T + timedelta(days=3)},
                                   {"quote": "The board approved a buyback of shares at Rs 4,000"}])
def test_different_events_stay_apart(other):
    assert len(dedupe([_event("a"), _event("b", **other)])) == 2


def _raw(con, item):
    con.execute("insert into events_raw values (?, ?, ?, ?, ?, ?, ?, 'kept', NULL)",
                [item.url, item.source, item.title, item.symbol, item.published_at, item.fetched_at, str(item.text_path)])


def test_pipeline_stores_one_event_and_marks_every_item(con, fake, tmp_path):
    for url, text in (("https://b/1", TEXT), ("https://n/1", TEXT + " "), ("https://n/2", "Another filing, about something else.")):
        _raw(con, _item(tmp_path, url, text=text))
    fake.script([_answer(), _answer(), _answer(quote="Nowhere in the filing at all")])
    assert process_events(con, get=lambda u: b"") == 1
    ev = con.execute("select symbol, sources, quote from events").fetchall()
    assert len(ev) == 1 and len(ev[0][1]) == 2
    assert dict(con.execute("select status, count(*) from events_raw group by 1").fetchall()) == {"labelled": 2, "rejected": 1}
    assert process_events(con, get=lambda u: b"") == 0


def test_model_down_leaves_items_for_later(con, fake, tmp_path):
    _raw(con, _item(tmp_path))
    fake.raise_unavailable()
    assert process_events(con, get=lambda u: b"") == 0
    assert con.execute("select status from events_raw").fetchall() == [("kept",)]


def test_later_copy_joins_the_stored_event(con, fake, tmp_path):
    _raw(con, _item(tmp_path, "https://n/1"))
    fake.script([_answer(), _answer()])
    process_events(con, get=lambda u: b"")
    _raw(con, _item(tmp_path, "https://b/1", when=T + timedelta(hours=2)))
    process_events(con, get=lambda u: b"")
    assert [len(r[0]) for r in con.execute("select sources from events").fetchall()] == [2]


def test_eval_set_is_complete():
    rows = [json.loads(x) for x in (Path(__file__).parent / "eval" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 40 and len({r["text"] for r in rows}) == 40
    assert {r["type"] for r in rows if r["relevant"]} == set(TYPES)
    assert all(r["materiality"] in ("low", "medium", "high") for r in rows if r["relevant"])


def test_score_eval():
    rows = [{"text": TEXT, "symbol": "TCS", "relevant": True, "type": "results_surprise", "materiality": "high"},
            {"text": "x", "symbol": "TCS", "relevant": False}]

    class L:
        relevant, type, materiality, quote = True, "results_surprise", "low", "Revenue for the quarter rose 12%"

    s = score_eval(rows, lambda text, symbol: L)
    assert s == {"n": 2, "relevant": 0.5, "type": 1.0, "materiality": 0.0, "quote_found": 1.0, "failed": 0}


FILING = ("Beta Consumer Limited: Unaudited results. Net profit for the quarter declined 38% to Rs 410 crore as raw material "
          "inflation could not be passed on. Volume growth was negative 4%. The company plans 80 new outlets next year.")


def test_garbled_copy_snaps_to_the_real_sentence():
    real = "Net profit for the quarter declined 38% to Rs 410 crore as raw material inflation could not be passed on."
    assert source_passage("Net profit for the quarter declined 38% to Rs 41:00 crore as raw material inflation could not be passed on.", FILING) == real
    assert source_passage(real[:60], FILING) == real[:60]  # an exact part is kept as it is
    assert source_passage("Volume growth was negative 4%. The company plans 80 new", FILING) in FILING


@pytest.mark.parametrize("fake", ["Profit tripled on record margins across every business", "Net profit rose", "",
                                  "The board approved a buyback of equity shares worth Rs 410 crore"])
def test_invented_passage_does_not_snap(fake):
    assert source_passage(fake, FILING) is None


def test_event_stores_the_source_text_and_no_invented_figure(fake, tmp_path):
    fake.script([_answer(quote="Revenue for the quarter rose 12% to Rs 1,2:00 crore, ahead of our guidance.", summary="Revenue rose 21%.")])
    e = label_event(_item(tmp_path))
    assert quote_found(e.quote, TEXT) and "1,200" in e.quote
    assert "21" not in e.summary


def test_second_copy_of_a_filing_costs_no_model_call(con, fake, tmp_path):
    body = "\n--- filing ---\nTo the Exchange. " + TEXT + " The board met today and approved the accounts." * 5
    _raw(con, _item(tmp_path, "https://n/1", text="NSE cover note" + body))
    _raw(con, _item(tmp_path, "https://b/1", when=T + timedelta(minutes=2), text="BSE cover note" + body.replace("The board", "THE  BOARD")))
    fake.script([_answer()])
    assert process_events(con, get=lambda u: b"") == 1
    assert fake.calls == 1
    assert con.execute("select sources from events").fetchall() == [(["https://n/1", "https://b/1"],)]
    assert dict(con.execute("select url, status from events_raw").fetchall()) == {"https://n/1": "labelled", "https://b/1": "duplicate"}


def test_model_reads_the_filing_not_the_cover_note(con, fake, tmp_path):
    cover = "TCS has informed the Exchange about Financial Results"
    filing = TEXT + " The board met today and approved the accounts." * 5
    fake.script([_answer(quote=cover)])
    assert label_event(_item(tmp_path, text=f"{cover}\n--- filing ---\n{filing}")) is None  # boilerplate proves nothing
    assert cover not in str(fake.last_messages)
    fake.script([_answer(quote=cover)])
    assert label_event(_item(tmp_path, "https://n/2", text=f"{cover}\n--- filing ---\n")) is not None  # a scan has no text
