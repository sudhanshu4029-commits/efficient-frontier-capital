"""IIMA four factors and the risk-free rate, stored in decimals."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from efc.db import insert_df

IIMA_PAGE = "https://faculty.iima.ac.in/iffm/Indian-Fama-French-Momentum/"
IIMA_FILE = "FourFactors_and_Market_Returns_Monthly_SurvivorshipBiasAdjusted.csv"


def parse_iima(path: Path) -> pd.DataFrame:
    """IIMA monthly file (percent, 'YYYY-MM') → decimals with calendar month-end dates."""
    raw = pd.read_csv(path, na_values=["NA"])
    me = pd.PeriodIndex(raw["Date"].astype(str), freq="M").to_timestamp(how="end").normalize()
    out = pd.DataFrame({"month_end": me, "mkt_rf": raw["MF"] / 100, "smb": raw["SMB"] / 100,
                        "hml": raw["HML"] / 100, "wml": raw["WML"] / 100, "rf": raw["RF"] / 100})
    return out.dropna().reset_index(drop=True)


def store_factors(con, f: pd.DataFrame, downloaded_at: datetime) -> None:
    con.execute("delete from factors")
    insert_df(con, "insert into factors select month_end::DATE, mkt_rf, smb, hml, wml, "
              "'IIMA', dl from _df", f.assign(dl=downloaded_at))


def store_rf(con, f: pd.DataFrame, downloaded_at: datetime, extend_to=None) -> int:
    """rf from IIMA RF. Months after the last IIMA month carry the last value forward and are
    flagged `rf_carried_forward` in data_flags. Returns the number of carried months."""
    rf = f[["month_end", "rf"]].assign(src="IIMA")
    carried = 0
    if extend_to is not None:
        last = rf["month_end"].max()
        extra = pd.date_range(last + pd.offsets.MonthEnd(1), pd.Timestamp(extend_to), freq="ME")
        if len(extra):
            carried = len(extra)
            rf = pd.concat([rf, pd.DataFrame({"month_end": extra, "rf": rf["rf"].iloc[-1],
                                              "src": "IIMA_carried_forward"})])
            con.execute("delete from data_flags where kind = 'rf_carried_forward'")
            for d in extra:
                con.execute("insert into data_flags values (?, '_RF_', 'rf_carried_forward', ?,"
                            " false, ?)", [d.date(), float(rf["rf"].iloc[-1]), downloaded_at])
    con.execute("delete from rf")
    insert_df(con, "insert into rf select month_end::DATE, rf, src, dl from _df",
              rf.assign(dl=downloaded_at))
    return carried


def download_iima(raw_dir: Path, day: str) -> Path:
    import re

    import httpx

    page = httpx.get(IIMA_PAGE, timeout=60, headers={"User-Agent": "Mozilla/5.0"}).text
    name = re.findall(r'href="(DATA/\d{4}-\d{2}_' + re.escape(IIMA_FILE) + ')"', page)[0]
    out = raw_dir / "iima" / day / name.split("/")[-1]
    r = httpx.get(IIMA_PAGE + name, timeout=120, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    return out
