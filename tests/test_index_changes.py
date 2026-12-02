from datetime import date

import pandas as pd
import pytest

from efc.data.index_changes import parse_release
from efc.data.membership import build_membership, members_on
from efc.db import connect

OWN = """PRESS RELEASE
These changes shall become effective from
March 27, 2015 (close of March 26, 2015).
(1)  CNX Nifty Index
The following companies are being excluded:
Sr. No.  Company Name  Symbol
1 DLF Ltd. DLF
The following companies are being included:
Sr. No.  Company Name  Symbol
1 Idea Cellular Ltd. IDEA
(3)  CNX 100 Index
The following companies are being excluded:
Sr. No.  Company Name  Symbol
1 DLF Ltd. DLF
2 Larsen & Toubro Finance L&TFH
The following companies are being included:
Sr. No.  Company Name  Symbol
1 United Spirits Ltd. MCDOWELL-N
(4)  CNX 200 Index
The following company is being excluded:
1 Thermax Ltd. THERMAX
"""
HALVES = """Press Release
effective from March 31, 2022 (close of March 30, 2022).
1) NIFTY 50
The following company is being excluded:
Sr. No. Company Name Symbol
1 Indian Oil Corporation Ltd. IOC
The following company is being included:
1 Apollo Hospitals Enterprise Ltd. APOLLOHOSP
2) NIFTY Next 50
The following companies are being excluded:
1 Apollo Hospitals Enterprise Ltd. APOLLOHOSP
2 Aurobindo Pharma Ltd. AUROPHARMA
The following companies are being included:
1 Indian Oil Corporation Ltd. IOC
2 Zomato Ltd. ZOMATO
3) NIFTY 500
The following companies are being excluded:
1 Some Other Ltd. OTHER
"""


def test_own_section_is_read():
    c = parse_release(OWN)
    assert (c.effective, set(c.out), set(c.into), c.source) == (date(2015, 3, 27), {"DLF", "L&TFH"}, {"MCDOWELL-N"}, "own section")
    assert c.out["DLF"] == "DLF Ltd."


def test_moves_between_the_halves_cancel():
    c = parse_release(HALVES)
    assert (set(c.out), set(c.into), c.source) == ({"AUROPHARMA"}, {"ZOMATO"}, "halves")


def test_other_releases_are_none():
    assert parse_release("NSE Indices launches a new index") is None and parse_release("") is None


def _ch(rows):
    return pd.DataFrame(rows, columns=["date", "symbol", "action"])


@pytest.fixture
def con(tmp_path):
    return connect(tmp_path / "m.duckdb")


def test_a_name_can_leave_and_come_back(con):
    ch = _ch([(date(2015, 3, 27), "DLF", "exclude"), (date(2022, 9, 30), "DLF", "include")])
    build_membership(con, pd.DataFrame({"symbol": ["DLF", "TCS"]}), ch, start=date(2012, 1, 1))
    assert [("DLF" in members_on(d, con)) for d in (date(2014, 1, 1), date(2018, 1, 1), date(2023, 1, 1))] == [True, False, True]
    assert all("TCS" in members_on(d, con) for d in (date(2012, 1, 1), date(2026, 1, 1)))


def test_renamed_member_keeps_one_history(con):
    ch = _ch([(date(2020, 3, 27), "ADANITRANS", "include")])
    build_membership(con, pd.DataFrame({"symbol": ["ADANIENSOL"]}), ch, renames={"ADANITRANS": "ADANIENSOL"})
    assert members_on(date(2019, 1, 1), con) == [] and members_on(date(2021, 1, 1), con) == ["ADANIENSOL"]


def test_a_missing_exit_is_closed_at_the_next_known_review(con):
    ch = _ch([(date(2021, 3, 31), "YESBANK", "include"), (date(2021, 9, 30), "X", "include")])
    gaps = build_membership(con, pd.DataFrame({"symbol": ["X"]}), ch, return_gaps=True)
    assert "YESBANK" in members_on(date(2021, 6, 1), con) and "YESBANK" not in members_on(date(2021, 10, 1), con)
    assert gaps == ["YESBANK joined 2021-03-31 and its exit is missing"]


def test_a_missing_return_is_a_gap_too(con):
    ch = _ch([(date(2019, 9, 27), "ABB", "exclude")])
    gaps = build_membership(con, pd.DataFrame({"symbol": ["ABB"]}), ch, return_gaps=True)
    assert "ABB" in members_on(date(2019, 1, 1), con) and "ABB" in members_on(date(2026, 1, 1), con)
    assert gaps == ["ABB left 2019-09-27 and its return is missing"]


def test_2016_wording_scrips():
    c = parse_release(OWN.replace("companies are", "scrips are").replace("company is", "scrip is"))
    assert set(c.out) == {"DLF", "L&TFH"}
