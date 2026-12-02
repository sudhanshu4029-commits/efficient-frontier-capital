from datetime import date, datetime

import pandas as pd
import pytest

from efc.db import connect, insert_df
from efc.research.thesis import (
    KPI,
    Catalyst,
    KillCriterion,
    Thesis,
    check_theses,
    load_coverage,
    load_thesis,
    save_thesis,
)

Q = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]


def _thesis(**kw):
    base = dict(symbol="TOYCO", thesis="Margins recover.", variant_view="Street is too low.",
                catalysts=[], kpis=[], risks=["pricing"], kill_criteria=[], updated_at=datetime(2025, 1, 1))
    return Thesis(**(base | kw))


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "t.duckdb")
    rows = []
    for q, m in zip(Q, [0.22, 0.19, 0.18], strict=True):  # EBITDA margin
        filed = pd.Timestamp(q) + pd.Timedelta(days=20)
        rows += [("TOYCO", q, "revenue", 100.0, filed), ("TOYCO", q, "ebitda", 100 * m, filed)]
    insert_df(c, "insert into fin_quarterly select s, q::DATE, i, v, a from _df", pd.DataFrame(rows, columns=list("sqiva")))
    return c


KILL = KillCriterion(item="ebitda_margin", op="<", value=0.20, periods=2)


def test_kill_fires_only_after_two_consecutive_quarters(con, tmp_path):
    save_thesis(_thesis(kill_criteria=[KILL]), tmp_path)
    assert check_theses(con, date(2025, 8, 1), tmp_path) == []  # one breach filed so far
    a = check_theses(con, date(2025, 11, 1), tmp_path)
    assert [(x.symbol, x.kind) for x in a] == [("TOYCO", "kill")]
    assert "ebitda_margin" in a[0].detail


def test_unfiled_quarter_is_not_used(con, tmp_path):
    save_thesis(_thesis(kill_criteria=[KILL]), tmp_path)
    assert check_theses(con, date(2025, 10, 5), tmp_path) == []  # Sept quarter ended but not filed


def test_catalyst_window(con, tmp_path):
    cats = [Catalyst(date=date(2025, 8, 6), description="Q1 results"), Catalyst(date=date(2025, 9, 30), description="later"),
            Catalyst(date=date(2025, 7, 1), description="past")]
    save_thesis(_thesis(catalysts=cats), tmp_path)
    a = check_theses(con, date(2025, 8, 1), tmp_path)
    assert [x.kind for x in a] == ["catalyst_due"] and "Q1 results" in a[0].detail


def test_kpi_miss(con, tmp_path):
    save_thesis(_thesis(kpis=[KPI(name="margin", item="ebitda_margin", direction="up", threshold=0.20),
                              KPI(name="cost", item="ebitda_margin", direction="down", threshold=0.30)]), tmp_path)
    a = check_theses(con, date(2025, 11, 1), tmp_path)
    assert [(x.kind, "margin" in x.detail) for x in a] == [("kpi_miss", True)]


def test_round_trip_and_bad_item(tmp_path):
    t = _thesis(kill_criteria=[KILL])
    p = save_thesis(t, tmp_path)
    assert p == tmp_path / "TOYCO" / "thesis.yaml" and load_thesis("TOYCO", tmp_path) == t
    with pytest.raises(ValueError):
        KillCriterion(item="vibes", op="<", value=1, periods=1)


def test_coverage_template_loads():
    cov = load_coverage()
    assert {"TCS", "INFY", "HCLTECH", "WIPRO"} <= set(cov["IT"])
    assert {"HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA"} <= set(cov["FMCG"])


def test_kill_alert_flags_the_human_view_but_changes_nothing(con, tmp_path):
    from efc.research.thesis import run_thesis_checks
    from efc.views.schema import Source, View
    from efc.views.store import get_view, save_view

    entered = datetime(2025, 9, 20)
    src = Source(url="u", title="t", quote="q", published_at=datetime(2025, 9, 1))
    kw = dict(kind="absolute", long=["TOYCO"], q=0.02, confidence=0.6, p_hit=0.6, rationale="r", sources=[src], as_of=entered)
    human = save_view(con, View(**kw, source_type="human", analyst="S"))
    ai = save_view(con, View(**kw, source_type="ai", analyst="desk"))
    other = save_view(con, View(**(kw | {"long": ["OTHER"]}), source_type="human", analyst="S"))
    before = get_view(con, human)
    save_thesis(_thesis(kill_criteria=[KILL]), tmp_path)
    for _ in range(2):  # a second run must not repeat the alert
        alerts = run_thesis_checks(con, date(2025, 11, 1), tmp_path)
    assert [a.kind for a in alerts] == ["kill"]
    flags = dict(con.execute("select id, needs_review from views").fetchall())
    assert flags == {human: True, ai: False, other: False}
    assert get_view(con, human) == before
    assert con.execute("select symbol, kind from alerts").fetchall() == [("TOYCO", "kill")]


def test_other_alerts_do_not_flag_views(con, tmp_path):
    from efc.research.thesis import run_thesis_checks

    save_thesis(_thesis(catalysts=[Catalyst(date=date(2025, 8, 6), description="Q1")]), tmp_path)
    run_thesis_checks(con, date(2025, 8, 1), tmp_path)
    assert con.execute("select kind from alerts").fetchall() == [("catalyst_due",)]


def test_missing_quarter_is_not_consecutive(con, tmp_path):
    con.execute("delete from fin_quarterly where quarter_end = '2025-06-30'")
    con.execute("update fin_quarterly set value_inr_cr = 10 where item = 'ebitda'")  # both remaining quarters breach
    save_thesis(_thesis(kill_criteria=[KILL]), tmp_path)
    assert check_theses(con, date(2025, 11, 1), tmp_path) == []


def test_example_file_is_valid():
    import yaml

    from efc.config import CONFIG_DIR

    Thesis(**yaml.safe_load((CONFIG_DIR / "thesis.example.yaml").read_text(encoding="utf-8")))
