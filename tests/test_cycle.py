import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from efc.cio.cycle import BOOKS, run_cycle
from efc.cio.steps import Step
from efc.config import get_settings
from efc.live import alerts, jobs
from efc.live.jobs import settle_pending, weekly_b
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.risk import compliance
from tests.test_walkforward import build

HOL = {date(2020, 12, 25)}
TS = datetime(2020, 12, 30, 19, 0)
DAY = TS.date()
TIER = {"provider": "fake", "model": "m", "max_retries": 0}
CFG = {"prompt_version": "p", "tiers": {"triage": TIER, "analyst": TIER, "advocate": TIER}, "providers": {"fake": {"default_model": "m"}}}
QUOTE = "Margin guidance was raised to 23% for the year"


class Clock:
    def __init__(self, t=TS):
        self.t = t

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "c.duckdb")


@pytest.fixture
def seen(monkeypatch):
    out = []
    monkeypatch.setattr(alerts, "send", out.append)
    return out


@pytest.fixture
def fake(con, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG, providers={"fake": f})
    yield f
    configure(reset=True)


@pytest.fixture
def event(con, tmp_path):
    p = tmp_path / "f.txt"
    p.write_text(f"The board met today. {QUOTE}.", encoding="utf-8")
    when = TS - timedelta(days=1)
    con.execute("insert into events_raw values ('https://x/1', 'nse', 't', 'S03', ?, ?, ?, 'labelled', 'guidance_change')", [when, when, str(p)])
    con.execute("insert into events values ('e1', 'S03', 'guidance_change', 'high', 'Guidance raised.', ?, ?, ['https://x/1'], now())", [QUOTE, when])


def _run(con, tmp_path, books=BOOKS, **kw):
    return run_cycle(con, DAY, books, clock=Clock(), holidays=HOL, snap_dir=tmp_path / "s", sources=[], **kw)


def _pending(con):
    return dict(con.execute("select book, target from pending_orders order by book").fetchall())


def _analyst(c=0.9):
    return json.dumps({"views": [{"kind": "absolute", "long": ["S03"], "short": [], "q": 0.06, "horizon_months": 3, "confidence": c,
                                  "p_hit": 0.7, "rationale": "r", "event_ids": ["e1"]}]})


def _advocate(strength="weak"):
    return json.dumps({"counter_case": "Priced in.", "strength": strength, "source_numbers": []})


def test_book_b_is_the_same_as_weekly_b(con, tmp_path, seen):
    other = build(tmp_path / "o.duckdb")
    weekly_b(other, TS, holidays=HOL, snap_dir=tmp_path / "o")
    _run(con, tmp_path, ("B",))
    assert _pending(con)["B"] == _pending(other)["B"]


def test_all_books_decide_settle_and_never_repeat(con, tmp_path, seen, fake):
    r = _run(con, tmp_path)
    assert set(r.per_book_status) == {"B", "C", "E", "H", "HE"} and set(r.per_book_status.values()) == {"traded"}
    assert len(list((tmp_path / "s").glob("*_2020-12-30.json"))) == 5
    before = _pending(con)
    assert before["H"] == before["B"] != before["C"]  # no human views yet, so H follows theory
    _run(con, tmp_path)
    assert con.execute("select count(*) from pending_orders").fetchall()[0][0] == 5
    assert settle_pending(con) > 0 and settle_pending(con) == 0
    assert con.execute("select count(distinct book) from nav").fetchall()[0][0] == 5
    steps = con.execute("select count(*), count(distinct (cycle_date, step, book)) from cycle_steps").fetchall()[0]
    assert steps[0] == steps[1]


def test_crash_after_construct_resumes_at_risk(con, tmp_path, seen, monkeypatch):
    calls = []
    real = jobs._decide
    monkeypatch.setattr(jobs, "_decide", lambda *a, **k: calls.append(1) or real(*a, **k))
    with monkeypatch.context() as m:
        m.setattr("efc.cio.cycle.check_limits", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _run(con, tmp_path, ("B",))
    assert _pending(con) == {}
    assert _run(con, tmp_path, ("B",)).per_book_status == {"B": "traded"}
    assert len(calls) == 1 and settle_pending(con) == con.execute("select count(*) from trades").fetchall()[0][0]


def test_resume_after_a_newer_close_decides_again(con, tmp_path, seen, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr("efc.cio.cycle.check_limits", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            run_cycle(con, DAY, ("B",), clock=Clock(TS.replace(hour=9)), holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    _run(con, tmp_path, ("B",))  # the evening: that day's close now counts
    assert con.execute("select as_of, decision_ts::date from pending_orders").fetchall() == [(DAY, DAY)]


def test_ai_view_moves_only_the_ai_books(con, tmp_path, seen, fake, event):
    fake.script([_analyst(), _advocate()])
    r = _run(con, tmp_path)
    p = {b: json.loads(t).get("S03", 0.0) for b, t in _pending(con).items()}
    assert r.ai_available and p["E"] > p["C"] and p["HE"] > p["H"] and p["B"] == p["H"]


def test_strong_challenge_is_used(con, tmp_path, seen, fake, event):
    fake.script([_analyst(0.8), _advocate("strong")])
    _run(con, tmp_path)
    rows = con.execute("select status, round(confidence, 2) from views order by status").fetchall()
    assert [r[0] for r in rows] == ["active", "superseded"] and rows[0][1] == pytest.approx(rows[1][1] / 2, abs=0.01)


def test_model_down_still_completes_every_book(con, tmp_path, seen, fake, event):
    fake.raise_unavailable()
    r = _run(con, tmp_path)
    assert r.ai_available is False and set(r.per_book_status.values()) == {"traded"}
    p = _pending(con)
    assert p["E"] == p["C"] and p["HE"] == p["C"]  # only the momentum view is left


def test_b_is_recorded_before_any_model_is_asked(con, tmp_path, seen, monkeypatch):
    when = []
    monkeypatch.setattr("efc.cio.cycle.prepare_ai", lambda *a, **k: when.append(set(_pending(con))) or True)
    _run(con, tmp_path)
    assert when == [{"B", "C", "H"}]


def test_stale_data_stops_every_book(con, tmp_path, seen, fake):
    con.execute("delete from prices_daily where date > '2020-12-24'")
    r = _run(con, tmp_path)
    assert set(r.per_book_status.values()) == {"stale_data"} and _pending(con) == {}
    assert len([a for a in seen if "STALE_DATA" in a]) == 1


def test_compliance_veto_holds_the_book(con, tmp_path, seen, monkeypatch):
    b = pd.Series(json.loads(_target_of(con, tmp_path)))
    other = build(tmp_path / "v.duckdb")
    monkeypatch.setattr(compliance, "restricted", lambda: {b.idxmax(): "test"})
    r = run_cycle(other, DAY, ("B",), clock=Clock(), holidays=HOL, snap_dir=tmp_path / "v", sources=[])
    assert r.per_book_status == {"B": "vetoed"} and any("restricted" in a for a in seen)
    assert other.execute("select status from pending_orders").fetchall() == [("held",)]
    assert settle_pending(other) == 0


def _target_of(con, tmp_path):
    _run(con, tmp_path, ("B",))
    return _pending(con)["B"]


def test_held_names_of_every_book_need_prices(con):
    con.execute("insert into positions values ('H', '2020-12-29', 'S07', 10, 1, 10, now())")
    con.execute("insert into cash values ('H', '2020-12-29', 0, now())")
    con.execute("update prices_daily set close = close / 2 where symbol = 'S07' and date = ?", [DAY])
    con.execute("delete from membership where symbol = 'S07'")
    assert any("S07" in p for p in jobs.data_problems(con, DAY, HOL))


def test_step_names():
    assert [s.name for s in Step] == ["REFRESH", "INTAKE", "TRIAGE", "LABEL", "ANALYSE", "CHALLENGE", "CHECK", "CONSTRUCT", "RISK",
                                      "COMPLIANCE", "TRADE", "SNAPSHOT", "REPORT"]


def test_settings_are_untouched():
    assert get_settings().limits.max_turnover == 0.30
