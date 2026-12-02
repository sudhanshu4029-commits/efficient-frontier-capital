import os
from datetime import date

import openpyxl
import pandas as pd
import pytest

from efc.db import connect, insert_df
from efc.research.dcf import Assumptions, Base, dcf, dcf_value, scenario, wacc
from efc.research.model_builder import build_company_model

A = Assumptions(rev_growth=[0.10, 0.10, 0.08, 0.08, 0.06], ebitda_margin=[0.25] * 5, tax_rate=0.25,
                capex_pct_rev=0.05, nwc_pct_rev=0.10, dep_pct_rev=0.04, terminal_g=0.05, kd=0.08, target_de=0.25)
BASE = Base(fy=2025, revenue=1000.0, net_debt=-50.0, shares_cr=10.0)


def test_wacc_hand_calc():
    # ke = 6.5% + 0.9×7% = 12.8%; E/V = 0.8, D/V = 0.2; kd after tax = 6%
    assert wacc(0.9, 0.065, 0.07, 0.08, 0.25, 0.25) == pytest.approx(0.8 * 0.128 + 0.2 * 0.06, abs=1e-6)


def test_dcf_hand_calc():
    r = dcf(BASE, A, beta=0.9, rf=0.065, erp=0.07)
    k = 0.1144
    rev, pv, prev = 1000.0, 0.0, 1000.0
    for t, g in enumerate(A.rev_growth, start=1):
        rev = prev * (1 + g)
        fcff = (0.25 * rev - 0.04 * rev) * 0.75 + 0.04 * rev - 0.05 * rev - 0.10 * (rev - prev)
        assert r.fcff[t - 1] == pytest.approx(fcff, abs=1e-4)
        pv += fcff / (1 + k) ** t
        prev = rev
    tv = fcff * 1.05 / (k - 0.05) / (1 + k) ** 5
    assert r.wacc == pytest.approx(k)
    assert r.ev == pytest.approx(pv + tv, abs=1e-4)
    assert r.equity_value == pytest.approx(r.ev + 50, abs=1e-4)
    assert r.per_share == pytest.approx(r.equity_value / 10, abs=1e-4)


def test_growth_at_or_above_wacc_is_refused():
    with pytest.raises(ValueError, match="terminal"):
        dcf(BASE, A.model_copy(update={"terminal_g": 0.12}), beta=0.9, rf=0.065, erp=0.07)


def test_five_years_required():
    with pytest.raises(ValueError):
        Assumptions(**{**A.model_dump(), "rev_growth": [0.1]})


def test_scenarios_are_ordered():
    v = {n: dcf(BASE, scenario(A, n), 0.9, 0.065, 0.07).per_share for n in ("bear", "base", "bull")}
    assert v["bear"] < v["base"] < v["bull"]
    assert scenario(A, "base") == A


@pytest.fixture
def con(tmp_path):
    from tests.test_walkforward import build

    c = build(tmp_path / "d.duckdb")  # S00..S29 in sectors SEC0..SEC5, data to 2020-12-31
    rows = []
    for s, k in (("S00", 1.0), ("S06", 2.0), ("S01", 3.0)):
        for fy, g in ((2019, 1.0), (2020, 1.1)):
            vals = {"revenue": 1000 * k * g, "ebitda": 250 * k * g, "pat": 150 * k * g, "depreciation": 40 * k,
                    "net_debt": -50 * k, "shares_out": 10.0, "total_assets": 900 * k, "equity": 600 * k,
                    "capex": 50 * k, "cfo": 180 * k}
            rows += [(s, fy, i, v, pd.Timestamp(f"{fy}-05-15")) for i, v in vals.items()]
    rows.append(("S00", 2021, "revenue", 9e9, pd.Timestamp("2021-05-15")))  # not filed yet on as_of
    insert_df(c, "insert into fin_annual select * from _df", pd.DataFrame(rows, columns=list("abcde")))
    insert_df(c, "insert into factors select month_end::DATE, 0.006, 0, 0, 0, 't', now() from _df",
              pd.DataFrame({"month_end": pd.date_range("2015-01-31", "2020-12-31", freq="ME")}))
    return c


def test_dcf_value_uses_only_filed_numbers(con):
    r = dcf_value(con, "S00", A, as_of=date(2020, 12, 31))
    assert r.inputs["base"].fy == 2020 and r.inputs["base"].revenue == pytest.approx(1100)
    assert r.inputs["erp"] == pytest.approx(0.072)
    assert r.inputs["rf"] == pytest.approx(1.005**12 - 1)


def test_no_fundamentals_is_a_clear_error(con):
    with pytest.raises(LookupError, match="S02"):
        dcf_value(con, "S02", A, as_of=date(2020, 12, 31))


def test_workbook_sheets_and_peers(con, tmp_path):
    p = build_company_model(con, "S00", A, as_of=date(2020, 12, 31), out_dir=tmp_path)
    assert p == tmp_path / "S00" / "model.xlsx"
    wb = openpyxl.load_workbook(p)
    assert wb.sheetnames == ["README", "Historicals", "Assumptions", "Projections", "DCF", "Peers", "Scenarios"]
    peers = [r[0].value for r in wb["Peers"].iter_rows(min_row=2) if r[0].value]
    assert set(peers) == {"S00", "S06", "S12", "S18", "S24"}  # SEC0 only
    inputs = [c for row in wb["Assumptions"].iter_rows() for c in row if c.font.color and c.font.color.rgb == "000000FF"]
    assert len(inputs) >= 17 and not any(str(c.value).startswith("=") for c in inputs)
    assert all(str(c.value).startswith("=") for c in wb["Projections"]["C"][1:] if c.value is not None and c.row in (3, 4))


@pytest.mark.skipif(not os.environ.get("EFC_EXCEL_TESTS"), reason="needs Excel or LibreOffice: set EFC_EXCEL_TESTS=1")
def test_recalculated_workbook_matches_python(con, tmp_path):
    from excel.recon import recalc

    p = build_company_model(con, "S00", A, as_of=date(2020, 12, 31), out_dir=tmp_path)
    recalc(p)
    ws = openpyxl.load_workbook(p, data_only=True)["DCF"]
    got = {r[0]: r[1:4] for r in ws.iter_rows(values_only=True) if r[0]}
    r0 = dcf_value(con, "S00", A, as_of=date(2020, 12, 31))
    for j, name in enumerate(("bear", "base", "bull")):
        want = dcf(r0.inputs["base"], scenario(A, name), r0.inputs["beta"], r0.inputs["rf"], r0.inputs["erp"])
        assert got["value per share (Rs)"][j] == pytest.approx(want.per_share, rel=0.005)
        assert got["wacc"][j] == pytest.approx(want.wacc, rel=1e-6)


def test_connect_has_fin_tables(tmp_path):
    t = {r[0] for r in connect(tmp_path / "z.duckdb").execute("show tables").fetchall()}
    assert {"fin_annual", "fin_quarterly"} <= t


def test_starter_assumptions_come_from_history_and_are_never_overwritten(con, tmp_path):
    from efc.research.model_builder import load_assumptions

    a = load_assumptions(con, "S00", date(2020, 12, 31), tmp_path)
    assert a.rev_growth[0] == pytest.approx(0.10) and a.ebitda_margin == pytest.approx([0.25] * 5)
    assert a.rev_growth[-1] == pytest.approx(a.terminal_g)  # fades to the terminal rate
    f = tmp_path / "S00" / "assumptions.yaml"
    f.write_text(f.read_text().replace("tax_rate: 0.25", "tax_rate: 0.3"))
    assert load_assumptions(con, "S00", date(2020, 12, 31), tmp_path).tax_rate == 0.3


def test_one_acquisition_year_does_not_set_the_starting_capex(con, tmp_path):
    from efc.research.model_builder import load_assumptions

    rows = [("S00", fy, i, v, pd.Timestamp(f"{fy}-05-15")) for fy, capex in ((2016, 50.0), (2017, 5000.0), (2018, 50.0))
            for i, v in (("revenue", 1000.0), ("ebitda", 250.0), ("depreciation", 40.0), ("capex", capex))]
    insert_df(con, "insert into fin_annual select * from _df", pd.DataFrame(rows, columns=list("abcde")))
    assert load_assumptions(con, "S00", date(2020, 12, 31), tmp_path).capex_pct_rev == pytest.approx(0.05, abs=0.006)
