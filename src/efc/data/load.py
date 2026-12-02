"""One-command refresh: optional downloads into data/raw/<kind>/<date>/, then rebuild every
data table from the latest raw folder of each kind. downloaded_at = that folder's date."""

import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from efc import audit
from efc.config import CONFIG_DIR
from efc.data import benchmark, factors, nse_daily
from efc.data.checks import flag_daily_jumps, flag_outliers, store_flags
from efc.data.membership import build_membership
from efc.data.past_members import merge_past
from efc.data.prices import (
    YFinanceSource,
    complete_rows,
    monthly_returns,
    store_actions,
    store_prices,
    store_returns,
)
from efc.data.universe import (
    download_constituents,
    load_constituents,
    seed_symbol_map,
    store_universe,
)
from efc.db import insert_df
from efc.live.calendar import expected_close, now_ist

PRICE_START = date(2006, 1, 1)
SLOW_REFRESH_DAYS = 7   # shares and factors are re-fetched at most weekly
MIN_COVERAGE = 0.95     # a download must cover this share of the symbols


def _latest(raw_dir: Path, kind: str) -> Path | None:
    d = raw_dir / kind
    folders = sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []
    return folders[-1] if folders else None


def _stamp(folder: Path) -> datetime:
    return datetime.fromisoformat(folder.name)


def needed_symbols(con) -> set[str]:
    """Names some book holds or is about to buy, or a view is about: their prices must survive every
    refresh, or the scorecard would lose the views on companies that leave the index."""
    held = con.execute("select distinct symbol from positions p where qty > 0 and date = "
                       "(select max(date) from cash c where c.book = p.book)").fetchall()
    pending = con.execute("select target from pending_orders where status = 'pending'").fetchall()
    stored = con.execute("select long, short from views where status <> 'rejected'").fetchall()
    used = con.execute("select payload from cycle_steps where step = 'CONSTRUCT'").fetchall()
    sides = [*stored, *((v["long"], v["short"]) for (p,) in used
                        for v in json.loads(p).get("views", []))]
    viewed = {s for long, short in sides for s in [*(long or []), *(short or [])]}
    return {r[0] for r in held} | {s for (t,) in pending if t for s in json.loads(t)} | viewed


def _carry_over(con, raw: pd.DataFrame, needed: set[str]) -> tuple[pd.DataFrame, list[str]]:
    """Keep the stored history of a needed name that the new download does not have (it left the
    index, or Yahoo had nothing today). NSE's daily files then extend it."""
    got = set(raw.dropna(subset=["close"])["ticker"].unique())
    lost = sorted(needed - got)
    if not lost:
        return raw, []
    old = con.execute("""
        select p.date, p.symbol ticker, p.open, p.close, p.adj_close, p.volume,
               coalesce(a.dividend, 0) dividend, coalesce(a.split, 0) split
        from prices_daily p left join corporate_actions a on a.symbol = p.symbol and a.date = p.date
        where p.symbol in (select unnest(?::VARCHAR[]))""", [lost]).df()
    old["date"] = pd.to_datetime(old["date"])
    raw = raw[~raw["ticker"].isin(lost)]
    return pd.concat([raw, old], ignore_index=True), sorted(old["ticker"].unique())


def _age_days(path: Path | None) -> float:
    return float("inf") if path is None else (date.today() - _stamp(path).date()).days


def _newest(raw_dir: Path, pattern: str) -> Path | None:
    files = sorted(raw_dir.glob(pattern), key=lambda p: p.parent.name)
    return files[-1] if files else None


def download_all(con, raw_dir: Path, through: date) -> list[str]:
    """Prices and the benchmark through the last finished session (required); constituents,
    shares and factors change slowly, so a failure there keeps the previous file (returned as a
    warning)."""
    day, warnings = date.today().isoformat(), []

    def optional(name, fn):
        try:
            fn()
        except Exception as e:
            warnings.append(f"{name}: {type(e).__name__}")

    optional("constituents", lambda: download_constituents(raw_dir))
    uni = _latest(raw_dir, "nifty100")
    syms = load_constituents(uni / "ind_nifty100list.csv")["symbol"].tolist()
    shares = _newest(raw_dir, "nifty100/*/shares.csv")
    if _age_days(shares and shares.parent) > SLOW_REFRESH_DAYS:
        optional("shares", lambda: download_shares(syms, uni / "shares.csv"))
    if _age_days(_latest(raw_dir, "iima")) > SLOW_REFRESH_DAYS:
        optional("iima", lambda: factors.download_iima(raw_dir, day))
    # Yahoo's gaps are filled from NSE's own files; the stale-data guard judges the result.
    optional("benchmark", lambda: benchmark.download_proxy(raw_dir, day, through))
    YFinanceSource(raw_dir).daily(sorted({*syms, *needed_symbols(con)}), PRICE_START, through)
    optional("nse_daily", lambda: warnings.extend(nse_daily.download_recent(raw_dir, through)))
    return warnings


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
    df = pd.DataFrame(rows).dropna()
    if len(df) < MIN_COVERAGE * len(symbols):
        raise RuntimeError(f"shares: only {len(df)}/{len(symbols)} symbols")
    df.to_csv(out, index=False)
    return out


def _benchmark_daily(raw_dir: Path) -> tuple[pd.DataFrame, str, datetime] | None:
    """Newest real TRI file, extended by the proxy once the TRI file is old; else the proxy."""
    files = sorted(raw_dir.glob("benchmark/*/*.csv"), key=lambda p: (p.parent.name, p.name))
    tri = [f for f in files if "proxy" not in f.name]
    proxy = [f for f in files if "proxy" in f.name]
    if not files:
        return None
    if not tri:
        d = nse_daily.apply_index(benchmark.parse_tri_csv(proxy[-1]), raw_dir)
        return d, "price_index_proxy", _stamp(proxy[-1].parent)
    d, source = benchmark.parse_tri_csv(tri[-1]), "niftyindices_tri"
    if proxy:
        longer = benchmark.splice(
            d, nse_daily.apply_index(benchmark.parse_tri_csv(proxy[-1]), raw_dir))
        if len(longer) > len(d):
            d, source = longer, "niftyindices_tri+proxy_tail"
    return d, source, _stamp(files[-1].parent)


def _check_not_partial(con, daily: pd.DataFrame) -> None:
    """`daily` is the download without past members, which never change and would hide a loss."""
    old = con.execute("select count(distinct symbol) from prices_daily where symbol not in "
                      "(select symbol from past_universe) or symbol in "
                      "(select symbol from universe)").fetchall()[0][0]
    new = daily["ticker"].nunique()
    if new < MIN_COVERAGE * old:
        raise RuntimeError(f"partial price download: {new} symbols, database has {old}; "
                           "nothing was replaced")


def refresh(con, raw_dir: Path, download: bool = True, through: date | None = None) -> dict:
    """through: last finished session to fetch (default: from the clock, IST)."""
    seed_symbol_map(con)
    out: dict = {}
    if download:
        out["warnings"] = download_all(con, raw_dir, through or expected_close(now_ist()))
    pfold = _latest(raw_dir, "prices")
    pfile = max(pfold.glob("*.parquet"), key=lambda p: p.stat().st_mtime)
    raw, out["carried_over"] = _carry_over(con, pd.read_parquet(pfile), needed_symbols(con))
    raw = nse_daily.apply_prices(raw, raw_dir)
    _check_not_partial(con, complete_rows(raw))
    past = _latest(raw_dir, "past_members")
    if past:  # after the NSE files, which would otherwise bring past names up to today
        raw = merge_past(raw, pd.read_parquet(past / "prices.parquet"))
    daily = complete_rows(raw)
    uni = _latest(raw_dir, "nifty100")
    cons = load_constituents(uni / "ind_nifty100list.csv")
    store_universe(con, cons, _stamp(uni))
    changes_csv = CONFIG_DIR / "nifty100_changes.csv"
    changes = pd.read_csv(changes_csv, parse_dates=["date"]) if changes_csv.exists() else None
    ren_csv = CONFIG_DIR / "symbol_renames.csv"
    renames = dict(pd.read_csv(ren_csv).values) if ren_csv.exists() else {}
    out["membership_mode"] = build_membership(con, cons, changes, renames=renames)
    shares = _newest(raw_dir, "nifty100/*/shares.csv")
    if shares:
        sh = pd.read_csv(shares)
        con.execute("delete from shares_outstanding")
        insert_df(con, "insert into shares_outstanding select symbol, shares, dl, dl from _df",
                  sh.assign(dl=_stamp(shares.parent)))
    from efc.portfolio.market_weights import note_method

    note_method(con)
    con.execute("delete from past_universe")
    if past:
        info = pd.read_csv(past / "names.csv").assign(dl=_stamp(past))
        own = CONFIG_DIR / "past_sectors.csv"
        if own.exists():
            info["sector"] = info["sector"].fillna(
                info["symbol"].map(dict(pd.read_csv(own)[["symbol", "sector"]].values)))
        insert_df(con, "insert into past_universe select symbol, sector, dl from _df "
                  "where sector is not null", info)
        insert_df(con, "insert into shares_outstanding select symbol, shares, dl, dl from _df "
                  "where shares is not null and symbol not in "
                  "(select symbol from shares_outstanding)", info)

    con.execute("delete from prices_daily")
    out["prices"] = store_prices(con, daily, _stamp(pfold))
    out["corporate_actions"] = store_actions(con, raw, _stamp(pfold))
    rets = monthly_returns(daily)
    con.execute("delete from returns_monthly")
    out["returns"] = store_returns(con, rets, _stamp(pfold))
    out["new_flags"] = store_flags(con, flag_outliers(rets))
    out["new_jump_flags"] = store_flags(con, flag_daily_jumps(daily))

    bench = _benchmark_daily(raw_dir)
    if bench:
        bdaily, source, stamp = bench
        benchmark.store_benchmark_daily(con, bdaily, source, stamp)
        benchmark.store_benchmark(con, benchmark.monthly_benchmark(bdaily), source, stamp)
        out["benchmark_source"] = source

    ifold = _latest(raw_dir, "iima")
    f = factors.parse_iima(sorted(ifold.glob("*.csv"))[-1])
    factors.store_factors(con, f, _stamp(ifold))
    out["rf_carried_months"] = factors.store_rf(con, f, _stamp(ifold),
                                                extend_to=rets["month_end"].max())
    audit.log(con, "data_refresh", date.today(), {"raw_dir": str(raw_dir), "download": download},
              out, "ok")
    return out
