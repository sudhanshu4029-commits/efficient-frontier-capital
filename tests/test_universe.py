from datetime import date
from pathlib import Path

import pytest

from efc.data.universe import load_constituents, resolve, seed_symbol_map, store_universe, to_yf
from efc.db import connect

FIX = Path(__file__).parent / "fixtures" / "nifty100_sample.csv"


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "t.duckdb")
    seed_symbol_map(c)
    return c


def test_to_yf():
    assert to_yf("TCS") == "TCS.NS"
    assert to_yf("M&M") == "M&M.NS"


def test_load_constituents_columns_and_sector():
    df = load_constituents(FIX)
    assert list(df.columns) == ["symbol", "company", "industry", "sector"]
    assert len(df) == 8
    row = df.set_index("symbol").loc["TCS"]
    assert row.industry == "Information Technology" and row.sector == "IT"
    assert df.set_index("symbol").loc["ITC"].sector == "FMCG"


def test_store_universe(con):
    store_universe(con, load_constituents(FIX))
    assert con.execute("select count(*) from universe").fetchone()[0] == 8
    store_universe(con, load_constituents(FIX))
    assert con.execute("select count(*) from universe").fetchone()[0] == 8


def test_resolve_hdfc_merger(con):
    assert resolve("HDFC", date(2023, 8, 1), con) == "HDFCBANK"
    assert resolve("HDFC", date(2023, 6, 1), con) == "HDFC"
    assert resolve("TCS", date(2023, 8, 1), con) == "TCS"
