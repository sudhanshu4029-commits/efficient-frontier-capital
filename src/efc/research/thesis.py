"""Investment theses (private YAML files) and the checks that watch them."""

import operator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from pydantic import BaseModel, Field, field_validator

from efc.config import CONFIG_DIR, ROOT

PRIVATE = ROOT / "research" / "private"
CATALYST_DAYS = 7
# Watchable quarterly measures: reported items, plus ratios and year-on-year growth.
ITEMS = ("revenue", "ebitda", "pat")
RATIOS = {"ebitda_margin": ("ebitda", "revenue"), "pat_margin": ("pat", "revenue")}
GROWTH = {"revenue_growth_yoy": "revenue", "ebitda_growth_yoy": "ebitda", "pat_growth_yoy": "pat"}
MEASURES = (*ITEMS, *RATIOS, *GROWTH)


class _Measured(BaseModel):
    item: str

    @field_validator("item")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in MEASURES:
            raise ValueError(f"unknown measure {v!r}; use one of {', '.join(MEASURES)}")
        return v


class Catalyst(BaseModel):
    date: date
    description: str


class KPI(_Measured):
    name: str
    direction: Literal["up", "down"]  # up: should stay at or above the threshold
    threshold: float


class KillCriterion(_Measured):
    op: Literal["<", ">"]
    value: float
    periods: int = Field(ge=1)


class Thesis(BaseModel):
    symbol: str
    thesis: str
    variant_view: str
    catalysts: list[Catalyst] = []
    kpis: list[KPI] = []
    risks: list[str] = []
    kill_criteria: list[KillCriterion] = []
    updated_at: datetime


class Alert(BaseModel):
    symbol: str
    kind: Literal["kill", "catalyst_due", "kpi_miss"]
    detail: str


def save_thesis(t: Thesis, root: Path = PRIVATE) -> Path:
    p = root / t.symbol / "thesis.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(t.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
    p.write_text(text, encoding="utf-8")
    return p


def load_thesis(symbol: str, root: Path = PRIVATE) -> Thesis:
    return Thesis(**yaml.safe_load((root / symbol / "thesis.yaml").read_text(encoding="utf-8")))


def load_coverage() -> dict[str, list[str]]:
    """Sector → symbols, from the private coverage.yaml or else the committed template."""
    own = CONFIG_DIR / "coverage.yaml"
    p = own if own.exists() else CONFIG_DIR / "coverage.example.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8"))["coverage"]


def quarterly_measures(con, symbol: str, as_of: date) -> pd.DataFrame:
    """Quarters × MEASURES, from results filed by as_of."""
    df = con.execute(
        "select quarter_end, item, value_inr_cr v from fin_quarterly where "
        "symbol = ? and as_of <= ?",
        [symbol, as_of],
    ).df()
    if df.empty:
        return pd.DataFrame(columns=MEASURES)
    w = df.pivot(index="quarter_end", columns="item", values="v").sort_index()
    # Every quarter gets a row, so a missing one breaks a run instead of being skipped over.
    every = pd.date_range(w.index.min(), w.index.max(), freq="QE-MAR").union(w.index)
    w = w.reindex(index=every, columns=ITEMS)
    for name, (num, den) in RATIOS.items():
        w[name] = w[num] / w[den]
    for name, item in GROWTH.items():
        year_ago = w[item].copy()
        year_ago.index = year_ago.index + pd.offsets.MonthEnd(12)
        w[name] = w[item] / year_ago.reindex(w.index) - 1
    return w


def _check(con, t: Thesis, as_of: date) -> list[Alert]:
    out = []
    q = quarterly_measures(con, t.symbol, as_of)
    for k in t.kill_criteria:
        last = q[k.item].tail(k.periods)
        hit = {"<": operator.lt, ">": operator.gt}[k.op](last, k.value)
        if len(last) == k.periods and hit.all():
            vals = ", ".join(f"{v:.3g}" for v in last)
            out.append(
                Alert(
                    symbol=t.symbol,
                    kind="kill",
                    detail=f"{k.item} {k.op} {k.value:g} for {k.periods} quarter(s): {vals}",
                )
            )
    for k in t.kpis:
        s = q[k.item].dropna()
        if len(s) and (
            s.iloc[-1] < k.threshold if k.direction == "up" else s.iloc[-1] > k.threshold
        ):
            out.append(
                Alert(
                    symbol=t.symbol,
                    kind="kpi_miss",
                    detail=f"{k.name}: {k.item} is "
                    f"{s.iloc[-1]:.3g}, threshold {k.threshold:g} ({k.direction})",
                )
            )
    for c in t.catalysts:
        if as_of <= c.date <= as_of + timedelta(days=CATALYST_DAYS):
            out.append(
                Alert(symbol=t.symbol, kind="catalyst_due", detail=f"{c.date}: {c.description}")
            )
    return out


def check_theses(con, as_of: date, root: Path = PRIVATE) -> list[Alert]:
    files = sorted(Path(root).glob("*/thesis.yaml"))
    return [a for f in files for a in _check(con, load_thesis(f.parent.name, root), as_of)]


def run_thesis_checks(con, as_of: date, root: Path = PRIVATE) -> list[Alert]:
    """Record new alerts. A kill alert marks the symbol's active human views for review; the views
    themselves never change."""
    from efc.views.store import active_views

    found = check_theses(con, as_of, root)
    now = datetime.combine(as_of, time.max)
    for a in found:
        seen = con.execute(
            "select 1 from alerts where symbol = ? and kind = ? and detail = ?",
            [a.symbol, a.kind, a.detail],
        ).fetchall()
        if not seen:
            con.execute(
                "insert into alerts values (?, ?, ?, ?, ?)",
                [as_of, a.symbol, a.kind, a.detail, datetime.now()],
            )
        if a.kind == "kill":
            for v in active_views(con, now, {"human"}):
                if a.symbol in (*v.long, *v.short):
                    con.execute("update views set needs_review = true where id = ?", [v.id])
    return found
