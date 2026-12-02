import json
from datetime import date, datetime, timedelta

import pytest

from efc import DISCLAIMER
from efc.cio import notify as notify_mod
from efc.cio.cycle import run_cycle
from efc.cio.notify import budget_alert, notify
from efc.config import get_settings
from efc.desks.ic_memo import ic_memo
from efc.live import alerts, scheduler
from efc.live.calendar import committee_day, first_trading_day
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.risk.limits import LimitReport
from tests.test_cycle import CFG, DAY, HOL, TIER, TS, Clock
from tests.test_walkforward import build

CFG_W = CFG | {"monthly_token_budget": 1000, "tiers": CFG["tiers"] | {"writer": TIER}}


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "o.duckdb")


@pytest.fixture
def seen(monkeypatch):
    out = []
    monkeypatch.setattr(alerts, "send", out.append)
    return out


@pytest.fixture
def fake(con, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG_W, providers={"fake": f})
    yield f
    configure(reset=True)


def test_holiday_monday_moves_the_committee_to_tuesday():
    hol = {date(2027, 1, 25)}  # a Monday
    assert committee_day(date(2027, 1, 27), hol) == date(2027, 1, 26)
    assert committee_day(date(2027, 1, 27), set()) == date(2027, 1, 25)
    assert first_trading_day(date(2027, 1, 20), {date(2027, 1, 1)}) == date(2027, 1, 4)


def test_jobs_are_on_the_planned_times():
    def at(role):
        return {(j[0], j[1]) for j in scheduler.jobs_for(role)}

    core, desks = at("core"), at("desks")
    assert {("refresh", "18:30"), ("refresh", "07:45"), ("committee", "09:00"), ("monthly", "19:00")} <= core
    assert {("intake", f"{h:02d}:00") for h in (11, 13, 15, 17)} | {("intake", "23:30")} <= desks and ("committee", "09:02") in desks
    assert ("prepare", "08:00") in desks


def test_core_role_never_runs_books_that_need_a_model():
    assert scheduler.ROLE_BOOKS == {"core": ("B", "C", "H"), "desks": ("E", "HE")}


def test_budget_alert_once_a_day(con, seen, fake):
    now = datetime(2026, 12, 10, 12)
    ins = "insert into llm_usage values (?, 'writer', ?, 'm', ?, 0, 1, 0, true, NULL)"
    con.execute(ins, [now, "claude_sdk", 790])
    con.execute(ins, [now, "ollama", 100000])  # local tokens are free
    budget_alert(con, now)
    assert seen == []
    con.execute(ins, [now, "claude_sdk", 20])
    budget_alert(con, now)
    budget_alert(con, now + timedelta(hours=3))
    assert len(seen) == 1 and "81%" in seen[0]
    budget_alert(con, now + timedelta(days=1))
    assert len(seen) == 2


def test_notify_is_a_no_op_without_a_bot(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert notify("x") is False


def test_notify_posts_and_never_raises(monkeypatch):
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(notify_mod, "_post", lambda url, data: sent.append((url, data)))
    assert notify("hello") is True and sent[0][1] == {"chat_id": "42", "text": "hello"}
    monkeypatch.setattr(notify_mod, "_post", lambda url, data: 1 / 0)
    assert notify("hello") is False


def _cycle(con, tmp_path, books=("B", "C")):
    return run_cycle(con, DAY, books, clock=Clock(), holidays=HOL, snap_dir=tmp_path / "s", sources=[])


def test_memo_has_facts_prose_and_disclaimer(con, tmp_path, seen, fake):
    _cycle(con, tmp_path)
    fake.script(["Both books follow theory this week."])
    p = ic_memo(con, DAY, tmp_path)
    text = p.read_text(encoding="utf-8")
    assert p == tmp_path / "ic" / "2020-12-30.md"
    assert text.count(DISCLAIMER) == 2 and "Both books follow theory" in text
    assert "| B | traded |" in text and "momentum_12_1" in text and "AI desks: available" in text


def test_memo_lists_every_vetoed_trade(con, tmp_path, seen, fake, monkeypatch):
    monkeypatch.setattr("efc.cio.cycle.compliance_check", lambda *a: LimitReport(False, ["restricted: X (client)"]))
    _cycle(con, tmp_path, ("B",))
    target = json.loads(con.execute("select payload->>'$.target' from cycle_steps where step = 'CONSTRUCT'").fetchall()[0][0])
    text = ic_memo(con, DAY, tmp_path / "m").read_text(encoding="utf-8")
    assert "| B | vetoed |" in text and "restricted: X (client)" in text
    vetoed = text.split("## Vetoed trades")[1].split("##")[0]
    assert len(target) >= 20 and all(s in vetoed for s in target)


def test_memo_says_when_the_model_was_missing(con, tmp_path, seen, fake):
    fake.raise_unavailable()
    when = TS - timedelta(days=1)
    con.execute("insert into events values ('e1', 'S03', 'guidance_change', 'high', 's', 'A quote that is long enough', ?, ['https://x/1'], now())", [when])
    run_cycle(con, DAY, ("E",), clock=Clock(), holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    text = ic_memo(con, DAY, tmp_path).read_text(encoding="utf-8")
    assert "AI desks: not available for part" in text and "[WRITE THIS SECTION]" in text


def test_new_thesis_alerts_are_sent_once(con, seen, monkeypatch):
    def check(c, day, *a):
        if not c.execute("select 1 from alerts").fetchall():
            c.execute("insert into alerts values (?, 'TCS', 'kill', 'margin', now()::timestamp)", [day])

    monkeypatch.setattr("efc.research.thesis.run_thesis_checks", check)
    scheduler.send_thesis_alerts(con, DAY)
    scheduler.send_thesis_alerts(con, DAY)
    assert len(seen) == 1 and "TCS" in seen[0] and "kill" in seen[0]


def test_memo_says_a_view_was_not_challenged(con, tmp_path, seen, fake):
    p = tmp_path / "f.txt"
    quote = "Margin guidance was raised to 23% for the year"
    p.write_text(quote, encoding="utf-8")
    when = TS - timedelta(days=1)
    con.execute("insert into events_raw values ('https://x/1', 'nse', 't', 'S03', ?, ?, ?, 'labelled', 'g')", [when, when, str(p)])
    con.execute("insert into events values ('e1', 'S03', 'guidance_change', 'high', 's', ?, ?, ['https://x/1'], now())", [quote, when])
    fake.script([json.dumps({"views": [{"kind": "absolute", "long": ["S03"], "short": [], "q": 0.06, "horizon_months": 3, "confidence": 0.8,
                                        "p_hit": 0.7, "rationale": "r", "event_ids": ["e1"]}]})])  # then the advocate finds no model
    run_cycle(con, DAY, ("E",), clock=Clock(), holidays=HOL, snap_dir=tmp_path / "s", sources=[])
    text = ic_memo(con, DAY, tmp_path).read_text(encoding="utf-8")
    assert "AI desks: not available for part" in text and "not challenged" in text


def test_memo_is_written_once_per_set_of_decisions(con, tmp_path, seen, fake, monkeypatch):
    made = []
    monkeypatch.setattr("efc.desks.ic_memo.ic_memo", lambda c, d: made.append(d) or tmp_path / "x.md")
    scheduler.write_memo(con, DAY)
    assert made == []  # nothing was decided
    _cycle(con, tmp_path, ("B",))
    scheduler.write_memo(con, DAY)
    scheduler.write_memo(con, DAY)
    assert made == [DAY]
    _cycle(con, tmp_path, ("C",))
    scheduler.write_memo(con, DAY)
    assert made == [DAY, DAY]


def test_desks_prepare_once_a_week_and_never_near_the_committee(con, monkeypatch):
    units = []
    monkeypatch.setattr(scheduler, "_with_db", lambda f: f(con))
    monkeypatch.setattr(scheduler, "label_backlog", lambda *a: None)
    monkeypatch.setattr("efc.cio.steps.ai_unit", lambda c, d, clock, **k: units.append(d) or len(units) % 3 != 0)
    scheduler.prepare(lambda: datetime(2027, 1, 4, 8, 0))
    assert len(units) == 3  # one unit of work per turn, until there is none left
    scheduler.prepare(lambda: datetime(2027, 1, 4, 8, 50))
    assert len(units) == 3
    for b in ("E", "HE"):
        con.execute("insert into pending_orders (book, decision_ts, as_of, status) values (?, '2027-01-04 09:02', '2027-01-01', 'settled')", [b])
    scheduler.prepare(lambda: datetime(2027, 1, 5, 8, 0))
    assert len(units) == 3  # this week is decided: no Claude tokens until the next one


def test_evening_start_waits_for_complete_data(con, monkeypatch):
    done = []
    monkeypatch.setattr(scheduler, "_with_db", lambda f: f(con))
    monkeypatch.setattr(scheduler, "decide", lambda *a, **k: done.append(k))
    monkeypatch.setattr("efc.cio.steps.ai_unit", lambda *a, **k: done.append("ai") or False)
    scheduler.evening_start(lambda: datetime(2026, 12, 31, 19, 15))  # the fixture's data ends in 2020
    assert done == []


def test_core_tries_again_before_the_open():
    assert [t for n, t, _ in scheduler.jobs_for("core") if n == "committee"] == ["09:00", "09:06", "09:11"]


def test_labelling_works_in_short_turns(con, monkeypatch):
    """The desk must let go of the database between turns, so it can't hold up book B."""
    turns = []
    monkeypatch.setattr(scheduler, "_with_db", lambda f: f(con))
    monkeypatch.setattr("efc.desks.events.process_events", lambda c, limit: turns.append(limit) or 0)
    left = iter([5, 2, 0])
    monkeypatch.setattr(scheduler, "_waiting", lambda c: next(left))
    scheduler.label_backlog(lambda: datetime(2026, 12, 7, 8, 10))
    assert turns == [scheduler.TURN, scheduler.TURN]
    monkeypatch.setattr(scheduler, "_waiting", lambda c: 5)
    scheduler.label_backlog(lambda: datetime(2026, 12, 7, 8, 55))  # too close to the committee
    assert len(turns) == 2


def test_monthly_pack_counts_the_first_month(con, tmp_path, monkeypatch):
    import efc.performance.factsheet as fs

    got = {}
    monkeypatch.setattr(fs, "factsheet", lambda c, book, end, navs, **k: got.update({book: navs}) or tmp_path / f"{book}.html")
    con.execute("insert into nav select 'B', last_day(d::DATE), 1e7 * (1.02 + 0.01 * i), now() from (select i, '2020-07-01'::DATE + to_months(i::INT) d from range(6) t(i))")
    con.execute("insert into nav values ('H', '2020-11-30', 1e7, now()), ('H', '2020-12-31', 1e7, now())")
    fs.monthly_pack(con, date(2021, 1, 4), tmp_path)
    assert list(got) == ["B"] and len(got["B"]) == 6  # H has two months, too few
    assert got["B"]["B"].iloc[0] == pytest.approx(1.02)  # measured from the starting capital
    r = con.execute("select ret from benchmark where month_end = '2020-07-31'").fetchall()[0][0]
    assert got["B"]["A"].iloc[0] == pytest.approx(1 + r)


def test_settings_name_the_start():
    assert get_settings().live_start == datetime(2026, 12, 31, 15, 30)


def test_desks_say_so_when_there_is_no_claude_login(seen, monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert scheduler.claude_login_ready() is False and "claude setup-token" in seen[0]
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    assert scheduler.claude_login_ready() is True and len(seen) == 1
