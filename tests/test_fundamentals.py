from datetime import date, datetime

import pandas as pd
import pytest

from efc.db import connect
from efc.research.fundamentals import CsvExportSource, ingest

# Same layout as a Screener.in "Export to Excel" Data Sheet (invented numbers).
ROWS = [
    ["COMPANY NAME", "TOYCO LTD"],
    ["PROFIT & LOSS"],
    ["Report Date", "2024-03-31", "2025-03-31"],
    ["Sales", 1000, 1200],
    ["Other Income", 20, 30],
    ["Depreciation", 40, 50],
    ["Interest", 10, 12],
    ["Profit before tax", 200, 250],
    ["Tax", 50, 60],
    ["Net profit", 150, 190],
    ["Quarters"],
    ["Report Date", "2025-03-31", "2025-06-30"],
    ["Sales", 310, 320],
    ["Net profit", 48, 50],
    ["Operating Profit", 70, 75],
    ["BALANCE SHEET"],
    ["Report Date", "2024-03-31", "2025-03-31"],
    ["Equity Share Capital", 10, 10],
    ["Reserves", 590, 700],
    ["Borrowings", 100, 90],
    ["Other Liabilities", 300, 320],
    ["Total", 1000, 1120],
    ["Net Block", 400, 450],
    ["Capital Work in Progress", 20, 30],
    ["Investments", 180, 200],
    ["Other Assets", 400, 440],
    ["Total", 1000, 1120],
    ["Cash & Bank", 60, 80],
    ["No. of Equity Shares", 100000000, 100000000],
    ["CASH FLOW:"],
    ["Report Date", "2024-03-31", "2025-03-31"],
    ["Cash from Operating Activity", 180, 210],
]


@pytest.fixture
def root(tmp_path):
    width = max(map(len, ROWS))
    pd.DataFrame([r + [None] * (width - len(r)) for r in ROWS]).to_csv(
        tmp_path / "TOYCO.csv", index=False, header=False)
    (tmp_path / "filing_dates.csv").write_text(
        "symbol,period_end,filed_on\nTOYCO,2025-06-30,2025-07-18\nTOYCO,2025-03-31,2025-05-02\n")
    return tmp_path


def _wide(df):
    return df.pivot(index="period_end", columns="item", values="value_inr_cr")


def test_vendor_names_map_to_canonical_items(root):
    a = _wide(CsvExportSource(root).annual("TOYCO")).loc[date(2025, 3, 31)]
    assert a["revenue"] == 1200 and a["pat"] == 190 and a["cfo"] == 210
    assert a["ebitda"] == 250 + 12 + 50 - 30  # before other income
    assert a["equity"] == 710 and a["total_liabilities"] == 410
    assert a["net_debt"] == 90 - 80
    assert a["capex"] == (450 + 30) - (400 + 20) + 50  # change in fixed assets + depreciation
    assert a["shares_out"] == pytest.approx(10.0)  # crore shares


def test_balance_sheet_balances(root):
    a = _wide(CsvExportSource(root).annual("TOYCO"))
    gap = (a["total_assets"] - a["total_liabilities"] - a["equity"]).abs() / a["total_assets"]
    assert (gap < 0.005).all()


def test_unbalanced_sheet_is_refused(root):
    p = root / "TOYCO.csv"
    p.write_text(p.read_text().replace("Reserves,590,700", "Reserves,590,900"))
    with pytest.raises(ValueError, match="2025-03-31"):
        CsvExportSource(root).annual("TOYCO")


def test_as_of_is_the_filing_date(root):
    q = CsvExportSource(root).quarterly("TOYCO")
    d = q.drop_duplicates("period_end").set_index("period_end")["as_of"]
    assert d[date(2025, 6, 30)] == datetime(2025, 7, 18, 23, 59)


def test_unknown_filing_date_uses_the_legal_deadline(root):
    a = CsvExportSource(root).annual("TOYCO").drop_duplicates("period_end").set_index("period_end")
    assert a.loc[date(2024, 3, 31), "as_of"] == datetime(2024, 5, 30, 23, 59)  # 60 days, never the year end


def test_ingest_is_idempotent(root, tmp_path):
    con = connect(tmp_path / "f.duckdb")
    for _ in range(2):
        ingest(con, CsvExportSource(root), ["TOYCO"])
    n, fy = con.execute("select count(*), max(fy) from fin_annual where item = 'revenue'").fetchall()[0]
    assert (n, fy) == (2, 2025)
    assert con.execute("select value_inr_cr from fin_quarterly where item='ebitda' and quarter_end='2025-06-30'").fetchall() == [(75.0,)]


def test_missing_export_says_what_to_do(tmp_path):
    with pytest.raises(FileNotFoundError, match="TCS"):
        CsvExportSource(tmp_path).annual("TCS")


def test_march_quarter_waits_sixty_days(root):
    (root / "filing_dates.csv").unlink()
    d = CsvExportSource(root).quarterly("TOYCO").drop_duplicates("period_end").set_index("period_end")["as_of"]
    assert d[date(2025, 3, 31)] == datetime(2025, 5, 30, 23, 59) and d[date(2025, 6, 30)] == datetime(2025, 8, 14, 23, 59)


def test_failed_ingest_keeps_the_old_rows(root, tmp_path, monkeypatch):
    con, src = connect(tmp_path / "g.duckdb"), CsvExportSource(root)
    ingest(con, src, ["TOYCO"])
    bad = src.quarterly("TOYCO").assign(value_inr_cr="not a number")
    monkeypatch.setattr(src, "quarterly", lambda s: bad)
    with pytest.raises(Exception):  # noqa: B017
        ingest(con, src, ["TOYCO"])
    for t in ("fin_annual", "fin_quarterly"):
        assert con.execute(f"select count(*) from {t}").fetchall()[0][0] > 0


def test_export_is_found_by_the_company_name_inside_it(root):
    (root / "TOYCO.csv").rename(root / "Toy Co.csv")  # the name a download gives it
    src = CsvExportSource(root, {"TOYCO": "Toyco Ltd.", "ITC": "ITC Ltd."})
    assert not src.annual("TOYCO").empty
    with pytest.raises(FileNotFoundError, match="ITC"):
        src.annual("ITC")


def test_blank_balance_sheet_cell_is_zero_and_still_checked(root):
    p = root / "TOYCO.csv"
    p.write_text(p.read_text().replace("Borrowings,100,90", "Borrowings,,90").replace("Reserves,590,", "Reserves,690,"))
    a = _wide(CsvExportSource(root).annual("TOYCO")).loc[date(2024, 3, 31)]
    assert a["borrowings"] == 0 and a["total_liabilities"] == 300 and a["net_debt"] == -60
    p.write_text(p.read_text().replace("Other Liabilities,300,320", "Other Liabilities,,320"))
    with pytest.raises(ValueError, match="2024-03-31"):
        CsvExportSource(root).annual("TOYCO")


def test_missing_cash_is_not_read_as_zero(root):
    p = root / "TOYCO.csv"
    p.write_text(p.read_text().replace("Cash & Bank,60,80", "Cash & Bank,,80"))
    w = _wide(CsvExportSource(root).annual("TOYCO"))
    assert "net_debt" not in w.loc[date(2024, 3, 31)].dropna() and w.loc[date(2025, 3, 31), "net_debt"] == 10
