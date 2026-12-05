from datetime import date

import pytest
from openpyxl import load_workbook

from efc import DISCLAIMER
from efc.interfaces import excel_pack, store
from efc.live import scheduler
from efc.quant.scl import run_scl
from tests.test_app_smoke import dbs  # noqa: F401  (a fixture)

CHARTS = ["Frontier", "CAL", "SML", "SCL", "Black-Litterman"]


@pytest.fixture
def pack(dbs, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EFC_REPORTS_DIR", str(tmp_path))
    con = store.open_read_only(dbs / "live.duckdb")
    return con, load_workbook(excel_pack.excel_pack(con, "202012"))


def rows(ws):
    return [[c for c in r if c is not None] for r in ws.iter_rows(values_only=True)]


def test_pack_has_five_chart_sheets_and_the_disclaimer_on_each(pack):
    wb = pack[1]
    assert wb.sheetnames == ["Summary", *CHARTS]
    assert all(wb[s]["A1"].value == DISCLAIMER for s in wb.sheetnames)
    assert all(len(wb[s]._charts) == 1 for s in CHARTS)


def test_summary_lists_the_months_decisions(pack):
    cells = [c for r in rows(pack[1]["Summary"]) for c in r]
    assert "2020-12-30" in cells and "B" in cells


def test_scl_sheet_matches_the_regression(pack):
    con, wb = pack
    got = dict(r[-2:] for r in rows(wb["SCL"]) if len(r) >= 2 and r[-2] in ("beta", "alpha a month %"))
    name = wb["SCL"]["A2"].value.split(":")[0]
    r = run_scl(con, date(2020, 12, 31)).loc[name]
    assert got["beta"] == pytest.approx(r["beta"], abs=1e-3)
    assert got["alpha a month %"] == pytest.approx(r["alpha"] * 100, abs=1e-3)


def test_black_litterman_sheet_uses_the_views_of_the_last_decision(pack):
    ws = pack[1]["Black-Litterman"]
    assert "S03" in " ".join(str(c) for r in rows(ws) for c in r)
    d = [r for r in rows(ws) if len(r) == 3 and isinstance(r[1], float)]
    assert len(d) == 10 and any(abs(r[1] - r[2]) > 0.01 for r in d)


def test_a_month_without_prices_is_refused(dbs, tmp_path):  # noqa: F811
    with pytest.raises(ValueError, match="no prices"):
        excel_pack.excel_pack(store.open_read_only(dbs / "live.duckdb"), "201001", tmp_path)


def test_the_monthly_job_writes_the_pack_once_and_only_after_go_live(dbs, tmp_path, monkeypatch):  # noqa: F811
    from datetime import datetime

    made, sent = [], []
    monkeypatch.setenv("EFC_REPORTS_DIR", str(tmp_path))
    monkeypatch.setattr(scheduler, "_with_db", lambda f: f(None))
    monkeypatch.setattr(scheduler.alerts, "send", sent.append)
    monkeypatch.setattr("efc.performance.factsheet.monthly_pack", lambda *a: [])

    def fake(con, month):
        made.append(month)
        p = tmp_path / f"ic_pack_{month}.xlsx"
        p.write_bytes(b"x")
        return p

    monkeypatch.setattr(excel_pack, "excel_pack", fake)
    monkeypatch.setattr("efc.interfaces.letter.DRAFTS", tmp_path / "drafts")
    def draft(con, m):
        made.append("letter " + m)
        p = tmp_path / "drafts" / f"letter_{m}.md"
        p.parent.mkdir(exist_ok=True)
        p.write_text("x")
        return p

    monkeypatch.setattr("efc.interfaces.letter.draft_letter", draft)
    for now in (datetime(2026, 12, 1, 19), datetime(2027, 1, 1, 19), datetime(2027, 2, 1, 19), datetime(2027, 2, 2, 19)):
        monkeypatch.setattr(scheduler, "now_ist", lambda now=now: now)
        scheduler.monthly()
    assert made == ["202701", "letter 202701"] and len(sent) == 2  # December has no fill yet
    (tmp_path / "drafts" / "letter_202701.md").unlink()  # approved: moved to reports/letters/
    (tmp_path / "letters").mkdir()
    (tmp_path / "letters" / "letter_202701.md").write_text("x")
    scheduler.monthly()
    assert made == ["202701", "letter 202701"]
