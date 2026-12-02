import json
from datetime import date, datetime, timedelta

import pytest

from efc.cio.cycle import BOOKS, run_cycle
from efc.cio.steps import Step
from efc.config import get_settings
from efc.live import alerts, jobs
from efc.live.jobs import settle_pending, weekly_b
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.risk import compliance
from efc.risk.limits import LimitReport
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


def _veto(*a):
    return LimitReport(False, ["restricted: X (client)"])


def test_compliance_veto_holds_the_book(con, tmp_path, seen, monkeypatch):
    monkeypatch.setattr("efc.cio.cycle.compliance_check", _veto)
    assert _run(con, tmp_path, ("B",)).per_book_status == {"B": "vetoed"} and any("restricted" in a for a in seen)
    assert con.execute("select status from pending_orders").fetchall() == [("held",)]
    assert settle_pending(con) == 0


def test_a_problem_in_one_books_holding_stops_only_that_book(con):
    con.execute("insert into positions values ('H', '2020-12-29', 'S07', 10, 1, 10, now())")
    con.execute("insert into cash values ('H', '2020-12-29', 0, now())")
    con.execute("update prices_daily set close = close / 2 where symbol = 'S07' and date = ?", [DAY])
    con.execute("delete from membership where symbol = 'S07'")
    assert any("S07" in p for p in jobs.data_problems(con, DAY, HOL, book="H"))
    assert jobs.data_problems(con, DAY, HOL, book="B") == []
    assert any("S07" in p for p in jobs.data_problems(con, DAY, HOL))  # the refresh looks at every book


def test_one_book_failing_to_settle_does_not_stop_the_others(con, tmp_path, seen, monkeypatch):
    _run(con, tmp_path, ("B", "C", "H"))
    real = jobs._settle_book
    monkeypatch.setattr(jobs, "_settle_book", lambda c, b, s: 1 / 0 if b == "B" else real(c, b, s))
    assert settle_pending(con) > 0
    assert {r[0] for r in con.execute("select distinct book from trades").fetchall()} == {"C", "H"}
    assert any("B" in a and "ZeroDivisionError" in a for a in seen)


class Jump:
    """A clock that passes the open while the decision is being computed."""

    def __init__(self, *times):
        self.times = list(times)

    def __call__(self):
        return self.times.pop(0) if len(self.times) > 1 else self.times[0]


def test_decision_recorded_after_the_open_does_not_fill_at_it(con, tmp_path, seen):
    before, after = datetime(2020, 12, 30, 9, 14, 50), datetime(2020, 12, 30, 9, 16)
    run_cycle(con, DAY, ("B",), clock=Jump(before, after), holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    assert con.execute("select decision_ts from pending_orders").fetchall() == [(after,)]
    settle_pending(con)
    assert con.execute("select distinct fill_date from trades").fetchall() == [(date(2020, 12, 31),)]


def test_decision_that_runs_past_the_close_uses_the_new_close(con, tmp_path, seen):
    t = Jump(datetime(2020, 12, 30, 15, 29), datetime(2020, 12, 30, 15, 31))
    run_cycle(con, DAY, ("B",), clock=t, holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    assert con.execute("select as_of from pending_orders").fetchall() == [(DAY,)]


def _second_event(con, tmp_path):
    p = tmp_path / "g.txt"
    p.write_text(f"Another company. {QUOTE}.", encoding="utf-8")
    when = TS - timedelta(days=1)
    con.execute("insert into events_raw values ('https://x/2', 'nse', 't', 'S04', ?, ?, ?, 'labelled', 'guidance_change')", [when, when, str(p)])
    con.execute("insert into events values ('e2', 'S04', 'guidance_change', 'high', 'Guidance raised.', ?, ?, ['https://x/2'], now())", [QUOTE, when])


def test_a_bad_answer_for_one_sector_does_not_block_the_next(con, tmp_path, seen, fake, event):
    _second_event(con, tmp_path)  # sectors SEC3, then SEC4
    fake.script(["not json", _analyst().replace("S03", "S04").replace("e1", "e2"), _advocate()])
    r = _run(con, tmp_path, ("E",))
    assert r.ai_available  # the model was there
    assert con.execute("select long from views").fetchall() == [(["S04"],)]


def test_drafts_left_by_a_stopped_pc_are_finished_next_day(con, tmp_path, seen, fake, event, monkeypatch):
    fake.script([_analyst()])
    with monkeypatch.context() as m:
        m.setattr("efc.cio.steps.check_view", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _run(con, tmp_path, ("E",))
    fake.script([_advocate()])
    run_cycle(con, date(2020, 12, 31), ("E",), clock=Clock(TS + timedelta(days=1)), holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    assert con.execute("select long, status from views").fetchall() == [(["S03"], "active")]


def test_crash_inside_a_challenge_leaves_it_to_be_done_again(con, tmp_path, seen, fake, event, monkeypatch):
    import efc.desks.advocate as adv

    fake.script([_analyst(0.8), _advocate("strong")])
    real, n = adv.save_view, []

    def dies_second(c, v):
        n.append(1)
        return real(c, v) if len(n) < 2 else 1 / 0

    with monkeypatch.context() as m:
        m.setattr(adv, "save_view", dies_second)
        with pytest.raises(ZeroDivisionError):
            _run(con, tmp_path, ("E",))
    assert con.execute("select count(*) from views").fetchall()[0][0] == 0
    later = Clock(TS + timedelta(hours=1))
    run_cycle(con, DAY, ("E",), clock=later, holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    assert sorted(r[0] for r in con.execute("select status from views").fetchall()) == ["active", "superseded"]


def test_stored_views_can_be_used_without_asking_a_model(con, tmp_path, seen, fake, event):
    _run(con, tmp_path, ("E",), ai=False)
    assert fake.calls == 0 and "E" in _pending(con)


def test_step_names():
    assert [s.name for s in Step] == ["REFRESH", "INTAKE", "TRIAGE", "LABEL", "ANALYSE", "CHALLENGE", "CHECK", "CONSTRUCT", "RISK",
                                      "COMPLIANCE", "TRADE", "SNAPSHOT", "REPORT"]


def test_settings_are_untouched():
    assert get_settings().limits.max_turnover == 0.30


def test_a_restricted_name_is_sold_not_vetoed_forever(con, tmp_path, seen, monkeypatch):
    _run(con, tmp_path, ("B",))
    top = max(json.loads(_pending(con)["B"]).items(), key=lambda x: x[1])[0]
    other = build(tmp_path / "r.duckdb")
    monkeypatch.setattr(compliance, "restricted", lambda: {top: "client"})
    r = run_cycle(other, DAY, ("B",), clock=Clock(), holidays=HOL, snap_dir=tmp_path / "r", sources=[])
    assert r.per_book_status == {"B": "traded"} and top not in json.loads(_pending(other)["B"])
