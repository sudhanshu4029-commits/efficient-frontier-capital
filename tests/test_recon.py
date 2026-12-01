from datetime import date

import numpy as np
import openpyxl
import pytest

from efc.data.load import refresh
from efc.db import connect
from efc.quant.scl import run_scl
from excel.build_twin import build_twin
from excel.recon import recon


def test_recon_pass_fail(tmp_path):
    log = tmp_path / "recon_log.csv"
    rows = recon("beta", {"TCS": 1.0473, "INFY": 1.0473}, {"TCS": 1.0471, "INFY": 1.0450},
                 tol=0.001, step="T10", log_path=log)
    status = {r.item: r.status for r in rows}
    assert status == {"TCS": "PASS", "INFY": "FAIL"}
    text = log.read_text()
    assert text.startswith("date,step,metric,item,python,excel,abs_diff,tol,status")
    assert text.count("\n") == 3


def test_recon_missing_excel_value_fails(tmp_path):
    rows = recon("beta", {"TCS": 1.0}, {}, tol=0.001, step="T10", log_path=tmp_path / "l.csv")
    assert rows[0].status == "FAIL"


def test_twin_layout_matches_python(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    as_of = date(2025, 12, 31)
    syms = ["TCS", "INFY", "ITC"]
    path = build_twin(con, syms, as_of, out=tmp_path / "twin.xlsx")
    wb = openpyxl.load_workbook(path)
    ws = wb["SCL"]
    hdr = [c.value for c in ws[1]]
    data = np.array([[c.value for c in row] for row in ws.iter_rows(min_row=2, max_row=61, min_col=2,
                                                                     max_col=2 + len(syms))], dtype=float)
    py = run_scl(con, as_of)
    for j, s in enumerate(syms, start=1):
        beta = np.polyfit(data[:, 0], data[:, j], 1)[0]
        assert beta == pytest.approx(py.loc[s, "beta"], abs=1e-9)
        assert hdr[1 + j] == s
    sm = wb["SCL_summary"]
    formulas = [c.value for c in sm["B"][1:4]]
    assert all(str(f).startswith("=SLOPE(") for f in formulas)


def test_twin_parts_sheets_and_reference(tmp_path, raw_dir):
    import pandas as pd

    from efc.config import Limits
    from excel.twin_parts import python_reference, tol_for

    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    syms = ["TCS", "INFY", "WIPRO", "HINDUNILVR", "ITC"]
    me = pd.date_range("2024-01-31", periods=12, freq="ME")
    perf = pd.DataFrame({"month_end": me, "r_B": np.linspace(-0.02, 0.03, 12),
                         "r_A": np.linspace(-0.01, 0.02, 12), "rf": 0.005})
    path = build_twin(con, syms, date(2025, 12, 31), out=tmp_path / "t.xlsx", parts=True, perf=perf)
    wb = openpyxl.load_workbook(path)
    for name in ["COV", "TANGENCY", "CAL", "BL", "PERF", "RECON"]:
        assert name in wb.sheetnames
    keys = [r[0].value for r in wb["RECON"].iter_rows(min_row=2)]
    assert {"tangency_sigma", "w_TCS", "ystar_4", "bl_INFY", "perf_sharpe"} <= set(keys)
    assert str(wb["BL"]["B14"].value).startswith("=B3+")
    assert "MINVERSE" in str(wb["BL"]["B12"].value)
    assert "_xlfn.COVARIANCE.S" in str(wb["COV"]["B2"].value)
    assert tol_for("w_TCS") == 0.005 and tol_for("bl_TCS") == 1e-4
    from efc.quant.scl import excess_panel
    wide, _ = excess_panel(con, date(2025, 12, 31), 60)
    ref = python_reference(wide[syms].dropna(), pd.Series({s: "X" + s for s in syms}),
                           pd.Series(0.2, index=syms), 2.0, perf,
                           limits=Limits(max_stock=0.4, max_sector=0.6))
    assert abs(sum(ref[f"w_{s}"] for s in syms) - 1) < 1e-6


def test_recon_excel_error_is_fail(tmp_path):
    rows = recon("beta", {"TCS": 1.0}, {"TCS": "#NAME?"}, tol=0.001, step="T17", log_path=tmp_path / "l.csv")
    assert rows[0].status == "FAIL"
