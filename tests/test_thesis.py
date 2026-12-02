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
