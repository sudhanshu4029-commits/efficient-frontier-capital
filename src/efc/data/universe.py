"""Nifty 100 constituents, sectors, and the symbol map for renames and mergers."""

import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from efc.config import CONFIG_DIR

CONSTITUENTS_URL = "https://niftyindices.com/IndexConstituent/ind_nifty100list.csv"

# NSE industry (macro-economic sector) → short sector code used by the 25% sector cap.
SECTORS = {
    "Information Technology": "IT",
    "Fast Moving Consumer Goods": "FMCG",
    "Financial Services": "FIN",
    "Automobile and Auto Components": "AUTO",
    "Oil Gas & Consumable Fuels": "ENERGY",
    "Healthcare": "HEALTH",
    "Metals & Mining": "METALS",
    "Capital Goods": "CAPGOODS",
    "Construction": "CONSTR",
    "Construction Materials": "CEMENT",
    "Consumer Durables": "CONSDUR",
    "Consumer Services": "CONSSVC",
    "Power": "POWER",
    "Telecommunication": "TELECOM",
    "Chemicals": "CHEM",
    "Services": "SERVICES",
    "Realty": "REALTY",
    "Textiles": "TEXTILES",
    "Diversified": "DIVERSIFIED",
    "Media Entertainment & Publication": "MEDIA",
}


def normal_name(name: str) -> str:
    """Company name without case, punctuation, exchange codes or Ltd, for matching sources."""
    name = re.sub(r"\(\d+\)", " ", name.lower()).replace("&", " and ")
    words = re.sub(r"[^a-z0-9 ]", " ", name).split()
    return " ".join(w for w in words if w not in ("ltd", "limited", "the"))


def to_yf(symbol: str) -> str:
    return f"{symbol}.NS"


def load_constituents(csv_path: Path) -> pd.DataFrame:
    raw = pd.read_csv(csv_path)
    df = pd.DataFrame({
        "symbol": raw["Symbol"].str.strip(),
        "company": raw["Company Name"].str.strip(),
        "industry": raw["Industry"].str.strip(),
    })
    df["sector"] = df["industry"].map(SECTORS).fillna(df["industry"])
    return df


def store_universe(con, df: pd.DataFrame, downloaded_at: datetime | None = None) -> None:
    ts = downloaded_at or datetime.now()
    con.execute("delete from universe")
    con.executemany("insert into universe values (?, ?, ?, ?, ?)",
                    [[r.symbol, r.company, r.industry, r.sector, ts] for r in df.itertuples()])


def seed_symbol_map(con, csv_path: Path = CONFIG_DIR / "symbol_map.csv") -> None:
    m = pd.read_csv(csv_path, parse_dates=["effective_date"])
    con.execute("delete from symbol_map")
    now = datetime.now()
    con.executemany("insert into symbol_map values (?, ?, ?, ?, ?)",
                    [[r.old_symbol, r.new_symbol, r.effective_date.date(), r.reason, now]
                     for r in m.itertuples()])


def resolve(symbol: str, on: date, con) -> str:
    """Follow renames/mergers effective on or before `on` (chains allowed)."""
    seen = {symbol}
    while True:
        row = con.execute("select new_symbol from symbol_map where old_symbol = ? and "
                          "effective_date <= ? order by effective_date desc limit 1",
                          [symbol, on]).fetchone()
        if not row or row[0] in seen:
            return symbol
        symbol = row[0]
        seen.add(symbol)


def download_constituents(raw_dir: Path) -> Path:
    """Fetch the current Nifty 100 list from niftyindices.com into data/raw/nifty100/<date>/."""
    import httpx

    out = raw_dir / "nifty100" / date.today().isoformat() / "ind_nifty100list.csv"
    r = httpx.get(CONSTITUENTS_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=60,
                  follow_redirects=True)
    r.raise_for_status()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    return out
