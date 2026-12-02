"""Five-year FCFF valuation. Rs crore, annual rates. The assumptions are the analyst's."""

from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, Field

from efc.quant.scl import run_scl

YEARS = 5
# Scenario shifts to the base case: yearly growth, EBITDA margin, terminal growth.
SHIFTS = {"bear": (-0.03, -0.02, -0.01), "base": (0.0, 0.0, 0.0), "bull": (0.03, 0.02, 0.005)}

FiveYears = list[float]


class Assumptions(BaseModel):
    rev_growth: FiveYears = Field(min_length=YEARS, max_length=YEARS)
    ebitda_margin: FiveYears = Field(min_length=YEARS, max_length=YEARS)
    tax_rate: float
    capex_pct_rev: float
    nwc_pct_rev: float  # working capital needed per rupee of extra revenue
    dep_pct_rev: float
    terminal_g: float
    kd: float  # pre-tax cost of debt
    target_de: float
    other_assets_cr: float = 0.0  # non-operating assets the analyst chooses to count


@dataclass
class Base:
    fy: int
    revenue: float
    net_debt: float
    shares_cr: float


@dataclass
class DCFResult:
    ev: float
    equity_value: float
    per_share: float
    wacc: float
    fcff: list[float]
    inputs: dict = field(default_factory=dict)


def wacc(beta: float, rf: float, erp: float, kd: float, tax: float, target_de: float) -> float:
    e = 1 / (1 + target_de)
    return e * (rf + beta * erp) + (1 - e) * kd * (1 - tax)


def scenario(a: Assumptions, name: str) -> Assumptions:
    g, m, tg = SHIFTS[name]
    return a.model_copy(
        update={
            "rev_growth": [x + g for x in a.rev_growth],
            "ebitda_margin": [x + m for x in a.ebitda_margin],
            "terminal_g": a.terminal_g + tg,
        }
    )


def dcf(base: Base, a: Assumptions, beta: float, rf: float, erp: float) -> DCFResult:
    k = wacc(beta, rf, erp, a.kd, a.tax_rate, a.target_de)
    if a.terminal_g >= k:
        raise ValueError(f"terminal growth {a.terminal_g:.1%} is not below the WACC {k:.1%}")
    prev, pv, fcff = base.revenue, 0.0, []
    for t in range(YEARS):
        rev = prev * (1 + a.rev_growth[t])
        dep = a.dep_pct_rev * rev
        ebit = a.ebitda_margin[t] * rev - dep
        f = ebit * (1 - a.tax_rate) + dep - a.capex_pct_rev * rev - a.nwc_pct_rev * (rev - prev)
        fcff.append(f)
        pv += f / (1 + k) ** (t + 1)
        prev = rev
    ev = pv + fcff[-1] * (1 + a.terminal_g) / (k - a.terminal_g) / (1 + k) ** YEARS
    equity = ev - base.net_debt + a.other_assets_cr
    return DCFResult(
        ev,
        equity,
        equity / base.shares_cr,
        k,
        fcff,
        {"base": base, "beta": beta, "rf": rf, "erp": erp},
    )


def latest_annual(con, symbol: str, as_of: date) -> tuple[int, dict[str, float]]:
    """(fiscal year, items) of the last year whose results were filed by as_of."""
    rows = con.execute(
        """
        select fy, item, value_inr_cr from fin_annual where symbol = ? and as_of <= ? and fy = (
            select max(fy) from fin_annual where symbol = ? and as_of <= ?)
    """,
        [symbol, as_of, symbol, as_of],
    ).fetchall()
    if not rows:
        raise LookupError(f"no annual results for {symbol} filed by {as_of}")
    return rows[0][0], {i: v for _, i, v in rows}


def market_inputs(con, symbol: str, as_of: date) -> tuple[float, float, float]:
    """(beta, annual r_f, equity risk premium). ERP = mean IIMA market premium over its whole
    history to as_of, ×12 (docs/decisions.md)."""
    sc = run_scl(con, as_of)
    if symbol not in sc.index:
        raise LookupError(f"no beta for {symbol} on {as_of} (short history)")
    rf_m = con.execute(
        "select rf_monthly from rf where month_end <= ? order by month_end desc limit 1", [as_of]
    ).fetchall()[0][0]
    erp = con.execute(
        "select avg(mkt_rf) * 12 from factors where month_end <= ?", [as_of]
    ).fetchall()[0][0]
    return float(sc.loc[symbol, "beta"]), float((1 + rf_m) ** 12 - 1), float(erp)


def dcf_value(con, symbol: str, a: Assumptions, as_of: date | None = None) -> DCFResult:
    as_of = as_of or date.today()
    fy, x = latest_annual(con, symbol, as_of)
    base = Base(fy, x["revenue"], x["net_debt"], x["shares_out"])
    return dcf(base, a, *market_inputs(con, symbol, as_of))
