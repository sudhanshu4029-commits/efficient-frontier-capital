"""Risk room: what a live book looks like today. It reports and flags; it never changes weights."""

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from efc.config import get_settings
from efc.portfolio.risk_models import lw_cov_unbalanced
from efc.portfolio.strategy_b import adv_inr
from efc.quant.factor_model import COLS, four_factor
from efc.quant.scl import excess_panel, run_scl
from efc.risk.limits import check_limits
from efc.risk.stress import scenarios, stress
from efc.risk.var import hist_var, param_var, portfolio_returns

DRAWDOWN_REVIEW = 0.15


@dataclass
class RiskReport:
    book: str
    as_of: date
    var_h: float  # 95%, one month, loss relative to r_f, share of NAV
    var_p: float
    drawdown: float  # from the peak, positive
    top5: dict[str, float]
    sector_weights: dict[str, float]
    factor_exposures: dict[str, float]
    stress: dict[str, float]
    breaches: list[str] = field(default_factory=list)
    review_required: bool = False


def drawdown(con, book: str, as_of: date) -> float:
    nav = con.execute(
        "select nav_inr from nav where book = ? and date <= ? order by date", [book, as_of]
    ).df()["nav_inr"]
    return float(1 - nav.iloc[-1] / nav.max()) if len(nav) else 0.0


def monitor(con, book: str, as_of: date, config: dict | None = None) -> RiskReport | None:
    """None when the book holds nothing. Limits are checked on drifted weights, so a breach here is
    information, not an error: the next decision corrects it."""
    s = get_settings()
    pos = con.execute(
        "select symbol, value_inr from positions where book = ? and qty > 0 and date = "
        "(select max(date) from cash where book = ? and date <= ?)",
        [book, book, as_of],
    ).df()
    if pos.empty:
        return None
    w = pos.set_index("symbol")["value_inr"]
    nav = con.execute(
        "select nav_inr from nav where book = ? and date <= ? order by date desc limit 1",
        [book, as_of],
    ).fetchall()[0][0]
    invested = float(w.sum() / nav)  # the rest is cash, which does not move
    w = (w / w.sum()).sort_values(ascending=False)
    wide, _ = excess_panel(con, as_of, s.window_months)
    held = wide.reindex(columns=w.index)
    known = w[held.notna().sum() >= 12]
    known = known / known.sum()
    betas = run_scl(con, as_of, s.window_months, s.min_obs_months)["beta"]
    sectors = pd.Series(dict(con.execute("select symbol, sector from universe").fetchall()))
    by_sector = w.groupby(sectors.reindex(w.index).fillna("UNKNOWN")).sum()

    cov = lw_cov_unbalanced(held[known.index]) / 12
    past = portfolio_returns(known, held)
    f = con.execute("select * from factors").df()
    f = f.set_index(pd.to_datetime(f["month_end"]))[COLS].astype(float)
    common = f.index.intersection(past.index)
    factors = {}
    if len(common) >= 24:
        r = four_factor(past.loc[common], f.loc[common])
        factors = {"mkt": r.b_mkt, "smb": r.s_smb, "hml": r.h_hml, "wml": r.w_wml}

    rep = check_limits(w, betas, sectors, adv_inr(con, as_of), s)
    dd = drawdown(con, book, as_of)
    breaches = list(rep.breaches)
    if dd >= DRAWDOWN_REVIEW:
        breaches.append(f"drawdown {dd:.1%} from the peak: review required")
    config = scenarios() if config is None else config
    return RiskReport(
        book=book,
        as_of=as_of,
        var_h=invested * hist_var(known, held),
        var_p=invested * param_var(known, cov, held[known.index].mean()),
        drawdown=dd,
        top5={k: float(v) for k, v in w.head(5).items()},
        sector_weights={k: float(v) for k, v in by_sector.items()},
        factor_exposures=factors,
        stress={k: invested * stress(w, con, k, config, betas) for k in config},
        breaches=breaches,
        review_required=dd >= DRAWDOWN_REVIEW,
    )
