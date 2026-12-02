"""NSE's official end-of-day files (free, published each evening): equity bhavcopy and index closes.

Yahoo can publish a close many hours late, or a wrong one, for the newest sessions. For the last
few sessions these files fill the gaps and replace values that disagree."""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from efc.live.calendar import is_trading_day

BASE = "https://nsearchives.nseindia.com/content"
SESSIONS = 5          # recent sessions to keep checked against NSE
TOLERANCE = 0.005     # a Yahoo value further than this from NSE's is replaced
INDEX = "Nifty 100"
BHAV = "BhavCopy_NSE_CM_0_0_0_{:%Y%m%d}_F_0000.csv.zip"


def download_recent(raw_dir: Path, through: date, sessions: int = SESSIONS) -> list[str]:
    """Fetch missing files for the last `sessions` trading days. Returns what could not be had."""
    import io
    import zipfile

    import httpx

    missing, d = [], through
    with httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0"},
                      follow_redirects=True) as client:
        while sessions > 0:
            if is_trading_day(d):
                sessions -= 1
                out = raw_dir / "nse_daily" / d.isoformat()
                for name, url in (
                        ("bhavcopy.csv", f"{BASE}/cm/{BHAV.format(d)}"),
                        ("indices.csv", f"{BASE}/indices/ind_close_all_{d:%d%m%Y}.csv")):
                    if (out / name).exists():
                        continue
                    try:
                        r = client.get(url)
                        r.raise_for_status()
                        body = r.content
                        if url.endswith(".zip"):
                            z = zipfile.ZipFile(io.BytesIO(body))
                            body = z.read(z.namelist()[0])
                    except (httpx.HTTPError, zipfile.BadZipFile) as e:
                        missing.append(f"nse {name} {d}: {type(e).__name__}")
                        continue
                    out.mkdir(parents=True, exist_ok=True)
                    (out / name).write_bytes(body)
            d -= timedelta(days=1)
    return missing


def _files(raw_dir: Path, name: str) -> list[tuple[pd.Timestamp, Path]]:
    return [(pd.Timestamp(p.parent.name), p) for p in sorted(raw_dir.glob(f"nse_daily/*/{name}"))]


def apply_prices(daily: pd.DataFrame, raw_dir: Path) -> pd.DataFrame:
    """Yahoo's long frame with NSE values filled in or corrected for the sessions we have files for.
    NSE prices are as quoted, so they are put on Yahoo's split-adjusted basis first."""
    cols = ["open", "close", "adj_close", "volume"]
    out = daily.drop_duplicates(["date", "ticker"]).set_index(["date", "ticker"]).sort_index()
    for day, path in _files(raw_dir, "bhavcopy.csv"):
        b = pd.read_csv(path)
        b = b[b["SctySrs"].isin(["EQ", "BE"])].drop_duplicates("TckrSymb").set_index("TckrSymb")
        for sym in daily["ticker"].unique():
            if sym not in b.index:
                continue
            own = out.xs(sym, level="ticker")
            later = own[own.index > day]
            split = later["split"].replace(0, np.nan).prod() if "split" in later else 1.0
            o, c = b.at[sym, "OpnPric"] / split, b.at[sym, "ClsPric"] / split
            if day in own.index:
                y = own.loc[day]
                if abs(y["close"] / c - 1) <= TOLERANCE and abs(y["open"] / o - 1) <= TOLERANCE:
                    continue  # Yahoo agrees (a missing value never does)
            valid = later.dropna(subset=["close", "adj_close"])
            adj = valid["adj_close"].iloc[0] / valid["close"].iloc[0] if len(valid) else 1.0
            out.loc[(day, sym), cols] = [o, c, c * adj, b.at[sym, "TtlTradgVol"] * split]
    return out.reset_index()


def apply_index(proxy: pd.DataFrame, raw_dir: Path) -> pd.DataFrame:
    """[date, level] of the price index with NSE's official closes for the sessions we have."""
    s = proxy.set_index("date")["level"]
    for day, path in _files(raw_dir, "indices.csv"):
        i = pd.read_csv(path)
        hit = i[i["Index Name"].str.lower() == INDEX.lower()]
        if len(hit):
            s.loc[day] = float(hit["Closing Index Value"].iloc[0])
    return s.sort_index().rename("level").rename_axis("date").reset_index()
