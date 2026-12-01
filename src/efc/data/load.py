"""One-command refresh: optional downloads into data/raw/<kind>/<date>/, then rebuild every
data table from the latest raw folder of each kind. downloaded_at = that folder's date."""

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from efc import audit
from efc.config import CONFIG_DIR
from efc.data import benchmark, factors
from efc.data.checks import flag_daily_jumps, flag_outliers, store_flags
from efc.data.membership import build_membership
from efc.data.prices import YFinanceSource, monthly_returns, store_prices, store_returns
from efc.data.universe import (
    download_constituents,
    load_constituents,
    seed_symbol_map,
    store_universe,
)
from efc.db import insert_df

PRICE_START = date(2006, 1, 1)


def _latest(raw_dir: Path, kind: str) -> Path | None:
    d = raw_dir / kind
    folders = sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []
    return folders[-1] if folders else None


def _stamp(folder: Path) -> datetime:
    return datetime.fromisoformat(folder.name)


def download_all(con, raw_dir: Path) -> None:
    day = date.today().isoformat()
    csv = download_constituents(raw_dir)
    syms = load_constituents(csv)["symbol"].tolist()
    olds = [r[0] for r in con.execute("select distinct old_symbol from symbol_map").fetchall()]
    YFinanceSource(raw_dir).daily(sorted(set(syms) | set(olds)), PRICE_START, date.today())
    download_shares(syms, csv.parent / "shares.csv")
    factors.download_iima(raw_dir, day)
    benchmark.download_proxy(raw_dir, day)


def download_shares(symbols: list[str], out: Path) -> Path:
    """Latest shares outstanding per symbol (yfinance). Used for market-cap weights."""
    import yfinance as yf

    from efc.data.universe import to_yf

    rows = []
    for s in symbols:
        try:
            n = yf.Ticker(to_yf(s)).info.get("sharesOutstanding")
        except Exception:  # one bad ticker must not stop the refresh
            n = None
        rows.append({"symbol": s, "shares": n})
    pd.DataFrame(rows).dropna().to_csv(out, index=False)
    return out


def _benchmark_file(raw_dir: Path) -> tuple[Path, str] | None:
    """Prefer the newest real TRI file in any folder; else the newest proxy."""
    root = raw_dir / "benchmark"
    if not root.exists():
        return None
    files = sorted(root.glob("*/*.csv"), key=lambda p: (p.parent.name, p.name))
    tri = [f for f in files if "proxy" not in f.name]
    if tri:
        return tri[-1], "niftyindices_tri"
    return (files[-1], "price_index_proxy") if files else None


def refresh(con, raw_dir: Path, download: bool = True) -> dict:
    seed_symbol_map(con)
    if download:
        download_all(con, raw_dir)
    out: dict = {}
    uni = _latest(raw_dir, "nifty100")
    cons = load_constituents(uni / "ind_nifty100list.csv")
    store_universe(con, cons, _stamp(uni))
    changes_csv = CONFIG_DIR / "nifty100_changes.csv"
    changes = pd.read_csv(changes_csv, parse_dates=["date"]) if changes_csv.exists() else None
    out["membership_mode"] = build_membership(con, cons, changes)
    if (uni / "shares.csv").exists():
        sh = pd.read_csv(uni / "shares.csv")
        con.execute("delete from shares_outstanding")
        insert_df(con, "insert into shares_outstanding select symbol, shares, dl, dl from _df",
                  sh.assign(dl=_stamp(uni)))

    pfold = _latest(raw_dir, "prices")
    daily = pd.concat([pd.read_parquet(p) for p in sorted(pfold.glob("*.parquet"))])
    con.execute("delete from prices_daily")
    out["prices"] = store_prices(con, daily, _stamp(pfold))
    rets = monthly_returns(daily)
    con.execute("delete from returns_monthly")
    out["returns"] = store_returns(con, rets, _stamp(pfold))
    out["new_flags"] = store_flags(con, flag_outliers(rets))
    out["new_jump_flags"] = store_flags(con, flag_daily_jumps(daily))

    bf = _benchmark_file(raw_dir)
    if bf:
        path, source = bf
        store_benchmark_rows = benchmark.monthly_benchmark(benchmark.parse_tri_csv(path))
        benchmark.store_benchmark(con, store_benchmark_rows, source, _stamp(path.parent))
        out["benchmark_source"] = source

    ifold = _latest(raw_dir, "iima")
    f = factors.parse_iima(sorted(ifold.glob("*.csv"))[-1])
    factors.store_factors(con, f, _stamp(ifold))
    out["rf_carried_months"] = factors.store_rf(con, f, _stamp(ifold),
                                                extend_to=rets["month_end"].max())
    audit.log(con, "data_refresh", date.today(), {"raw_dir": str(raw_dir), "download": download},
              out, "ok")
    return out
