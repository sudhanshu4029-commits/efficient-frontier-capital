"""Company financials from per-symbol vendor exports, as canonical items in Rs crore.

`as_of` is the day the results were filed (filing_dates.csv). Without one it is the legal filing
deadline, never the period end, so nothing is used before it could have been known."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol

import pandas as pd
import yaml

from efc.config import CONFIG_DIR
from efc.data.universe import normal_name
from efc.db import transaction

CRORE = 1e7
BALANCE_TOLERANCE = 0.005
COLS = ["symbol", "period_end", "item", "value_inr_cr", "as_of"]


class FundamentalsSource(Protocol):
    def annual(self, symbol: str) -> pd.DataFrame: ...
    def quarterly(self, symbol: str) -> pd.DataFrame: ...


class CsvExportSource:
    """Reads .xlsx (sheet "Data Sheet") or .csv exports laid out as in line_items.yaml. A file is
    matched by name (<SYMBOL>.xlsx) or else by the company name in its first row."""

    def __init__(self, root: Path, companies: dict[str, str] | None = None):
        self.root, self.companies = Path(root), companies or {}
        self.cfg = yaml.safe_load((CONFIG_DIR / "line_items.yaml").read_text(encoding="utf-8"))

    @staticmethod
    def _read(p: Path) -> list[list]:
        df = (pd.read_excel(p, sheet_name="Data Sheet", header=None) if p.suffix == ".xlsx"
              else pd.read_csv(p, header=None))
        return df.values.tolist()

    def _sheet(self, symbol: str) -> list[list]:
        files = sorted(p for p in self.root.glob("*") if p.suffix in (".xlsx", ".csv")
                       and p.name != "filing_dates.csv" and not p.name.startswith("~$"))
        for p in files:
            if p.stem == symbol:
                return self._read(p)
        want = normal_name(self.companies.get(symbol, ""))
        for p in files if want else []:
            sheet = self._read(p)
            if normal_name(str(sheet[0][1])) == want:
                return sheet
        raise FileNotFoundError(f"no export for {symbol} in {self.root}")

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
        days = self.cfg["filing_deadline_days"]

        def deadline(p: date) -> date:
            return p + timedelta(days=days["annual" if p.month == 3 else kind])

        out = wide.rename_axis("period_end").reset_index().melt(
            "period_end", var_name="item", value_name="value_inr_cr").dropna()
        out["symbol"] = symbol
        out["as_of"] = [datetime.combine(filed.get(p) or deadline(p), time(23, 59))
                        for p in out["period_end"]]
        return out[COLS].reset_index(drop=True)

    def annual(self, symbol: str) -> pd.DataFrame:
        sheet = self._sheet(symbol)
        # The export leaves a zero blank (no borrowings); the balance check below catches real gaps.
        w = pd.concat([self._section(sheet, "annual_pl"),
                       self._section(sheet, "balance_sheet").pipe(
                           lambda b: b.fillna(dict.fromkeys(b.columns.drop("cash"), 0.0))),
                       self._section(sheet, "cash_flow")], axis=1).sort_index()
        w["ebitda"] = w["pbt"] + w["interest"] + w["depreciation"] - w["other_income"]
        w["equity"] = w["share_capital"] + w["reserves"]
        w["total_liabilities"] = w["borrowings"] + w["other_liabilities"]
        w["net_debt"] = w["borrowings"] - w["cash"]
        w["shares_out"] = w.pop("shares_count") / CRORE
        w["capex"] = (w["net_block"] + w["cwip"]).diff() + w["depreciation"]
        gap = (w["total_assets"] - w["total_liabilities"] - w["equity"]).abs() / w["total_assets"]
        bad = gap[~(gap <= BALANCE_TOLERANCE)]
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
        rows_a = [[r.symbol, r.period_end.year, r.item, float(r.value_inr_cr), r.as_of]
                  for r in a.itertuples()]
        rows_q = [[r.symbol, r.period_end, r.item, float(r.value_inr_cr), r.as_of]
                  for r in q.itertuples()]
        with transaction(con):
            for table, rows in (("fin_annual", rows_a), ("fin_quarterly", rows_q)):
                con.execute(f"delete from {table} where symbol = ?", [sym])
                con.executemany(f"insert into {table} values (?, ?, ?, ?, ?)", rows)
        out[sym] = len(a) + len(q)
    return out
