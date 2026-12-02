import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from efc.backtest.ablation import (
    LeakageError,
    ablation_table,
    factor_check,
    leakage_audit,
    run_ablation,
    trial_count,
)
from efc.backtest.deflated import deflated_sharpe
from efc.backtest.walkforward import run_strategy
from tests.test_walkforward import build

WIN = {"short": (date(2018, 1, 31), date(2019, 6, 30), ("A", "B", "C"))}


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "a.duckdb")


def test_deflated_sharpe_matches_the_published_example():
    # Bailey & López de Prado (2014): annual SR 2.5, 1250 days, 100 trials, annual V[SR] = 1/2
    sr = 2.5 / np.sqrt(250)
    assert deflated_sharpe(sr, 100, -3, 10, 1250, var_trials=0.5 / 250) == pytest.approx(0.9004, abs=1e-3)


def test_one_trial_is_the_plain_probabilistic_sharpe():
    assert deflated_sharpe(0.0, 1, 0, 3, 100) == pytest.approx(0.5)
    assert deflated_sharpe(0.2, 10, 0, 3, 100) < deflated_sharpe(0.2, 1, 0, 3, 100)


def test_momentum_book_differs_from_theory_and_pays_costs(con):
    b = run_strategy(con, "B", *WIN["short"][:2])
    c = run_strategy(con, "C", *WIN["short"][:2])
    assert len(b) == len(c) and (c["nav_net"] < c["nav_gross"]).all()
    assert abs(b["nav_gross"].iloc[-1] - c["nav_gross"].iloc[-1]) > 1e-6


def test_table_is_after_costs_and_the_benchmark_has_no_alpha(con, tmp_path):
    df = run_ablation(con, WIN)
    t = pd.read_csv(ablation_table(df, tmp_path, n_trials=3)).set_index("book")
    r = df[df["book"] == "C"]["nav_net"]
    net = r.pct_change().fillna(r.iloc[0] - 1)
    assert t.loc["C", "ann_return"] == pytest.approx(net.mean() * 12)
    assert t.loc["C", "sharpe_lo"] < t.loc["C", "sharpe"] < t.loc["C", "sharpe_hi"]
    assert np.isnan(t.loc["A", "jensen_alpha"]) and np.isnan(t.loc["A", "t_alpha"])
    assert 0 <= t.loc["B", "deflated_sharpe"] <= 1


def test_factor_check_uses_only_months_that_have_factors(con, tmp_path):
    df = run_ablation(con, WIN)
    m = sorted(df["month_end"].unique())[:-3]
    rng = np.random.default_rng(1)
    f = pd.DataFrame(rng.normal(0, 0.03, (len(m), 4)), columns=["mkt_rf", "smb", "hml", "wml"]).assign(month_end=m)
    out = pd.read_csv(factor_check(df, f, tmp_path))
    assert set(out["book"]) == {"B", "C"} and (out["n"] == len(m)).all()


def _decision(con, view_time, decided):
    v = {"id": "v1", "as_of": str(view_time)}
    con.execute("insert into cycle_steps values ('2026-12-31', 'CONSTRUCT', 'E', 'ok', ?, ?)", [json.dumps({"as_of": "2026-12-31", "views": [v]}), decided])
    con.execute("insert into pending_orders (book, decision_ts, as_of, status) values ('E', ?, '2026-12-31', 'pending')", [decided])


def test_audit_passes_a_clean_record_and_fails_a_late_view(con, tmp_path):
    at = datetime(2026, 12, 31, 19, 0)
    _decision(con, datetime(2026, 12, 31, 18, 59), at)
    assert "PASS" in leakage_audit(con, tmp_path).read_text(encoding="utf-8")
    con.execute("delete from cycle_steps")
    con.execute("delete from pending_orders")
    _decision(con, at, at)  # entered at the decision itself: already too late
    with pytest.raises(LeakageError):
        leakage_audit(con, tmp_path)
    assert "FAIL" in (tmp_path / "audit.md").read_text(encoding="utf-8")


def test_audit_checks_the_backtest_views_too(con, tmp_path):
    df = run_ablation(con, WIN)
    used = df.attrs["views"]
    assert used and all(u["as_of"] < u["decision_ts"] for u in used)
    leakage_audit(con, tmp_path, used)
    late = [{**used[0], "as_of": used[0]["decision_ts"]}]
    with pytest.raises(LeakageError):
        leakage_audit(con, tmp_path, late)


def test_only_variants_that_were_run_count_as_trials(tmp_path):
    p = tmp_path / "v.csv"
    p.write_text("date,variant,book,start,end,change,status\nx,B1,B,a,b,c,run\nx,C1,C,a,b,c,run\nx,D1,D,a,b,c,not run\nx,A,A,a,b,c,run\n")
    assert trial_count(p) == 2


def test_ablation_command_writes_everything_from_a_copy(con, tmp_path, monkeypatch):
    from efc.backtest import ablation

    con.execute("insert into factors select month_end, 0.01 * random(), random() / 50, random() / 50, random() / 50, 't', now() from rf")
    con.close()
    db = tmp_path / "a.duckdb"
    before = db.read_bytes()
    paths = ablation.run_all(db, tmp_path / "out", WIN, tmp_path / "paths.csv")
    assert [p.name for p in paths] == ["ablation_table.csv", "factor_check.csv", "audit.md"] and all(p.exists() for p in paths)
    assert db.read_bytes() == before
