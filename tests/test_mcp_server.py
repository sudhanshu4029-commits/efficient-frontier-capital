import asyncio
import json

import pytest

from efc import DISCLAIMER
from efc.interfaces import mcp_server, showcase
from tests.test_app_smoke import dbs  # noqa: F401  (a fixture)
from tests.test_showcase import SECRET, TODAY, names_in

TOOLS = {"why_held", "exposures", "last_rebalance", "view_history", "scorecard"}


@pytest.fixture
def live(dbs, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "live.duckdb"))


def ask(name, **args):
    """Through the server, as a client would, so the answer must be valid JSON."""
    r = asyncio.run(mcp_server.server.call_tool(name, args))
    out = json.loads(r.content[0].text)
    assert out["note"] == DISCLAIMER and out["prices_to"]
    return out


def test_only_the_five_read_only_tools_are_offered():
    assert {t.name for t in asyncio.run(mcp_server.server.list_tools())} == TOOLS


def test_why_held_shows_weights_and_the_view_behind_them(live):
    out = ask("why_held", ticker="s03.ns")
    by = {b["book"]: b for b in out["books"]}
    assert out["ticker"] == "S03" and set(by) == {"B", "C", "H"}
    h = by["H"]
    assert [v["from"] for v in h["views"]] == ["Sudhanshu"] and h["views"][0]["side"] == "does better"
    assert h["expected_with_views"] > h["expected_by_theory"]
    assert by["B"]["views"] == [] and by["B"]["expected_with_views"] == by["B"]["expected_by_theory"]
    assert 0 < h["index_weight"] < 1 and h["weight_now"] == pytest.approx(h["weight_decided"], abs=0.01)


def test_unknown_ticker_is_an_error_not_an_empty_answer(live):
    with pytest.raises(ValueError, match="NOPE is not"):
        mcp_server.why_held("nope")


def test_exposures_cover_every_live_book(live):
    books = ask("exposures")["books"]
    assert [b["book"] for b in books] == ["B", "C", "H"]
    assert all(sum(b["sector_weights"].values()) == pytest.approx(1, abs=1e-3) for b in books)


def test_last_rebalance_lists_what_was_bought(live):
    books = ask("last_rebalance")["books"]
    b = next(x for x in books if x["book"] == "B")
    assert b["date"] == "2020-12-30" and b["outcome"] == "traded" and b["filled_on"] == "2020-12-31"
    assert 0.9 < sum(b["buy"].values()) <= 1.01 and 0 < b["cost"] < 0.01


def test_view_history_has_source_counter_case_and_result(live):
    out = ask("view_history", ticker="S03")
    v = out["views"][0]
    assert v["sources"][0]["quote"] == "Margin was raised" and "Orders may slow" in v["counter_case"]
    assert v["result"] == "still running"
    assert ask("view_history", ticker="S04")["views"] == []


def test_scorecard_says_how_many_views_are_waiting(live):
    out = ask("scorecard")
    assert out["sources"] == [] and out["active_views"] == 1


def test_tools_work_before_the_first_decision(dbs, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "empty.duckdb"))
    assert ask("why_held", ticker="S03")["books"] == []
    assert ask("exposures")["books"] == [] and ask("last_rebalance")["books"] == []
    assert ask("view_history", ticker="S03")["views"] == [] and ask("scorecard")["sources"] == []


def test_showcase_mode_covers_the_tools_too(live, dbs, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EFC_SHOWCASE", "1")
    monkeypatch.setattr(showcase, "today", lambda: TODAY)
    text = json.dumps([ask("exposures"), ask("last_rebalance"), ask("scorecard")])
    assert names_in(text) == [] and not [s for s in SECRET if s in text]
    with pytest.raises(ValueError):
        mcp_server.why_held("S03")  # the real name means nothing there
    code = json.loads((dbs / "showcase_aliases.json").read_text())["S03"]
    out = ask("why_held", ticker=code)
    h = next(b for b in out["books"] if b["book"] == "H")
    assert 0 < h["index_weight"] < 1 and h["expected_with_views"] > h["expected_by_theory"]
    assert names_in(json.dumps(out)) == [] and not [s for s in SECRET if s in json.dumps(out)]
