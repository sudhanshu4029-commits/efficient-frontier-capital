from datetime import date, datetime

import pandas as pd
import pytest

from efc import audit
from efc.db import connect
from efc.risk import compliance
from efc.risk.compliance import compliance_check
from efc.risk.compliance import restricted as restricted_from_file
from efc.views.schema import Source, View

DAY, T = date(2026, 12, 7), datetime(2026, 12, 7, 8)
W = pd.Series({"TCS": 0.5, "INFY": 0.5})


def _view(url="https://x/1", kind="human", **kw):
    src = [Source(url=url, title="t", quote="q", published_at=T)] if kind != "quant" else []
    return View(kind="absolute", long=["TCS"], q=0.01, confidence=0.5, p_hit=0.5, rationale="r", sources=src, as_of=T,
                source_type=kind, analyst="a", **kw)


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(compliance, "restricted", lambda: {"YESBANK": "example"})
    c = connect(tmp_path / "c.duckdb")
    for step in ("REFRESH", "CONSTRUCT", "RISK"):
        audit.log(c, f"cycle:{step}", DAY, {"book": "H"}, {}, "ok")
    return c


def test_clean_book_passes(con):
    r = compliance_check(con, DAY, "H", W, [_view(), _view(kind="quant")])
    assert r.passed and r.breaches == []


def test_restricted_name_is_blocked(con):
    r = compliance_check(con, DAY, "H", pd.Series({"TCS": 0.9, "YESBANK": 0.1}), [])
    assert not r.passed and "YESBANK" in r.breaches[0]
    assert compliance_check(con, DAY, "H", pd.Series({"TCS": 1.0, "YESBANK": 0.0}), []).passed


def test_missing_audit_row_blocks(con):
    con.execute("delete from audit_log where step = 'cycle:RISK'")
    r = compliance_check(con, DAY, "H", W, [])
    assert not r.passed and "RISK" in r.breaches[0]


def test_another_books_or_days_rows_do_not_count(con):
    assert not compliance_check(con, DAY, "E", W, []).passed
    assert not compliance_check(con, date(2026, 12, 14), "H", W, []).passed


def test_view_without_a_public_link_blocks(con):
    r = compliance_check(con, DAY, "H", W, [_view(url="a friend told me")])
    assert not r.passed and "public source" in r.breaches[0]


def test_restricted_file_loads():
    assert isinstance(restricted_from_file(), dict)


def test_restricted_file_forms(tmp_path, monkeypatch):
    from efc.risk import compliance

    monkeypatch.setattr(compliance, "CONFIG_DIR", tmp_path)
    for text, want in (("restricted: [tcs, INFY]", {"TCS": "listed", "INFY": "listed"}), ("restricted: {tcs: employer}", {"TCS": "employer"}),
                       ("restricted: {}", {}), ("restricted:", {})):
        (tmp_path / "restricted.yaml").write_text(text)
        assert restricted_from_file() == want
