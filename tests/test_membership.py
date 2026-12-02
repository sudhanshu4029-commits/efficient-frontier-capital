from datetime import date

import pandas as pd
import pytest

from efc.data.membership import build_membership, members_on, membership_mode
from efc.db import connect

CURRENT = pd.DataFrame({"symbol": ["AAA", "BBB", "NEWCO"]})
CHANGES = pd.DataFrame({
    "date": [date(2016, 3, 31), date(2019, 9, 27)],
    "symbol": ["NEWCO", "OLDCO"],
    "action": ["include", "exclude"],
})


@pytest.fixture
def con(tmp_path):
    return connect(tmp_path / "t.duckdb")


def test_point_in_time(con):
    build_membership(con, CURRENT, CHANGES, start=date(2012, 1, 1))
    assert "NEWCO" in members_on(date(2016, 6, 30), con)
    assert "NEWCO" not in members_on(date(2016, 1, 29), con)
    assert "OLDCO" in members_on(date(2018, 1, 31), con)
    assert "OLDCO" not in members_on(date(2020, 1, 31), con)
    assert membership_mode(con) == "point_in_time"


def test_current_only(con):
    build_membership(con, CURRENT, None, start=date(2012, 1, 1))
    assert members_on(date(2013, 1, 31), con) == ["AAA", "BBB", "NEWCO"]
    assert membership_mode(con) == "current_only"


def test_a_name_missing_from_todays_list_is_not_a_member_today(con):
    """It joined at the newest review and then left without a row in the changes file."""
    today = date.today()
    last = pd.DataFrame({"date": [date(2016, 3, 31), date(2025, 9, 30)], "symbol": ["NEWCO", "GONE"], "action": ["include", "include"]})
    build_membership(con, CURRENT, last, start=date(2012, 1, 1))
    assert members_on(today, con) == sorted(CURRENT["symbol"])
    assert "GONE" in members_on(date(2025, 12, 31), con)
