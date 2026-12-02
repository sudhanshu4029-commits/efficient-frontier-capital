"""Company financials from per-symbol vendor exports, as canonical items in Rs crore.

`as_of` is the day the results were filed (filing_dates.csv). Without one it is the legal filing
deadline, never the period end, so nothing is used before it could have been known."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol

import pandas as pd
import yaml

from efc.config import CONFIG_DIR
from efc.db import insert_df, transaction

CRORE = 1e7
BALANCE_TOLERANCE = 0.005
COLS = ["symbol", "period_end", "item", "value_inr_cr", "as_of"]


class FundamentalsSource(Protocol):
    def annual(self, symbol: str) -> pd.DataFrame: ...
    def quarterly(self, symbol: str) -> pd.DataFrame: ...


class CsvExportSource:
    """Reads <root>/<SYMBOL>.xlsx (sheet "Data Sheet") or .csv, laid out as in line_items.yaml."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.cfg = yaml.safe_load((CONFIG_DIR / "line_items.yaml").read_text(encoding="utf-8"))

    def _sheet(self, symbol: str) -> list[list]:
        xlsx, csv = self.root / f"{symbol}.xlsx", self.root / f"{symbol}.csv"
        if xlsx.exists():
            df = pd.read_excel(xlsx, sheet_name="Data Sheet", header=None)
        elif csv.exists():
            df = pd.read_csv(csv, header=None)
        else:
            raise FileNotFoundError(f"no export for {symbol}: put {symbol}.xlsx in {self.root}")
        return df.values.tolist()

    def _section(self, sheet: list[list], name: str) -> pd.DataFrame:
        """Periods × canonical items for one section of the sheet."""
        sec = self.cfg["sections"][name]
        headers = {s["header"] for s in self.cfg["sections"].values()}
        label = [str(r[0]).strip() for r in sheet]
        start = label.index(sec["header"]) + 1
        end = next((i for i in range(start, len(label)) if label[i] in headers), len(label))
        dates: list = []
        items: dict[str, list] = {}
        for i in range(start, end):
            if label[i] == "Report Date":
                dates = [pd.Timestamp(v).date() if pd.notna(v) else None for v in sheet[i][1:]]
            elif label[i] in sec["rows"]:
                items[sec["rows"][label[i]]] = sheet[i][1:]
        df = pd.DataFrame(items, index=dates).apply(pd.to_numeric, errors="coerce")
        return df[df.index.notna()].dropna(how="all")

    def _long(self, symbol: str, wide: pd.DataFrame, kind: str) -> pd.DataFrame:
        f = self.root / "filing_dates.csv"
        filed: dict[date, date] = {}
        if f.exists():
            d = pd.read_csv(f, parse_dates=["period_end", "filed_on"])
            d = d[d["symbol"] == symbol]
            filed = dict(zip(d["period_end"].dt.date, d["filed_on"].dt.date, strict=True))
        wait = timedelta(days=self.cfg["filing_deadline_days"][kind])
        out = wide.rename_axis("period_end").reset_index().melt(
            "period_end", var_name="item", value_name="value_inr_cr").dropna()
        out["symbol"] = symbol
        out["as_of"] = [datetime.combine(filed.get(p, p + wait), time()) for p in out["period_end"]]
        return out[COLS].reset_index(drop=True)

    def annual(self, symbol: str) -> pd.DataFrame:
        sheet = self._sheet(symbol)
        w = pd.concat([self._section(sheet, s) for s in ("annual_pl", "balance_sheet",
                                                         "cash_flow")], axis=1).sort_index()
        w["ebitda"] = w["pbt"] + w["interest"] + w["depreciation"] - w["other_income"]
        w["equity"] = w["share_capital"] + w["reserves"]
        w["total_liabilities"] = w["borrowings"] + w["other_liabilities"]
        w["net_debt"] = w["borrowings"] - w["cash"]
        w["shares_out"] = w.pop("shares_count") / CRORE
        w["capex"] = (w["net_block"] + w["cwip"]).diff() + w["depreciation"]
        gap = (w["total_assets"] - w["total_liabilities"] - w["equity"]).abs() / w["total_assets"]
        bad = gap[gap > BALANCE_TOLERANCE]
        if len(bad):
            raise ValueError(f"{symbol}: balance sheet does not balance for "
                             + ", ".join(map(str, bad.index)))
        return self._long(symbol, w, "annual")

    def quarterly(self, symbol: str) -> pd.DataFrame:
        return self._long(symbol, self._section(self._sheet(symbol), "quarterly"), "quarterly")


def ingest(con, source: FundamentalsSource, symbols: list[str]) -> dict[str, int]:
    """Replace each symbol's rows in fin_annual and fin_quarterly. Returns rows per symbol."""
    out = {}
    for sym in symbols:
        a, q = source.annual(sym), source.quarterly(sym)
        with transaction(con):
            con.execute("delete from fin_annual where symbol = ?", [sym])
            con.execute("delete from fin_quarterly where symbol = ?", [sym])
        insert_df(con, "insert into fin_annual select symbol, year(period_end::DATE), item, "
                  "value_inr_cr, as_of from _df", a)
        insert_df(con, "insert into fin_quarterly select symbol, period_end::DATE, item, "
                  "value_inr_cr, as_of from _df", q)
        out[sym] = len(a) + len(q)
    return out
