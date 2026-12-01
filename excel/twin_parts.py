"""Excel twin parts 2–3: covariance, tangency (Solver), CAL, Black–Litterman, performance.

Every number the recon checks is exposed on a RECON sheet as `key | =formula`, so recon reads
one sheet. Python computes the same keys in `python_reference`.
"""

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.utils import get_column_letter as col

from efc.config import get_settings
from efc.performance.measures import measures
from efc.portfolio.black_litterman import ViewSpec, bl_posterior, idzorek_omega, views_to_pq
from efc.portfolio.cal import cal_allocations
from efc.portfolio.equilibrium import implied_returns
from efc.portfolio.risk_models import sample_cov
from efc.portfolio.tangency import tangency

VIEWS = [ViewSpec(kind="absolute", long=["TCS"], short=[], q=0.02, confidence=0.6),
         ViewSpec(kind="relative", long=["INFY"], short=["WIPRO"], q=0.03, confidence=0.4)]
A_CLIENTS = (2, 4, 8)


def _rng(sheet, c0, c1, r0, r1=None):
    r1 = r0 if r1 is None else r1
    return f"{sheet}!${col(c0)}${r0}:${col(c1)}${r1}"


def add_parts(wb: Workbook, symbols, sectors: pd.Series, w_mkt: pd.Series, lam: float,
              perf: pd.DataFrame | None, n_rows: int) -> list[tuple[str, str]]:
    """Append sheets; return [(key, formula)] for the RECON sheet. SCL sheet holds monthly
    excess returns in rows 2..n_rows+1, stocks from column C."""
    s, k = get_settings(), len(symbols)
    lim, tau = s.limits, s.tau
    recon: list[tuple[str, str]] = []
    last = n_rows + 1
    # COV: annualised sample covariance of monthly excess returns.
    cv = wb.create_sheet("COV")
    cv.append(["", *symbols])
    for i in range(k):
        ci = col(i + 3)
        row = [symbols[i]]
        for j in range(k):
            cj = col(j + 3)
            row.append(f"=_xlfn.COVARIANCE.S(SCL!${ci}$2:${ci}${last},SCL!${cj}$2:${cj}${last})*12")
        cv.append(row)
    cov_row = lambda i: _rng("COV", 2, k + 1, i + 2)  # noqa: E731
    cov_all = _rng("COV", 2, k + 1, 2, k + 1)
    # TANGENCY: weights in row 2 are Solver's changing cells (seeded 1/k).
    tg = wb.create_sheet("TANGENCY")
    tg.append(["TANGENCY", *symbols])  # row 1
    tg.append(["weights", *[1.0 / k] * k])
    tg.append(["mu_excess_ann", *[f"=AVERAGE(SCL!${col(i + 3)}$2:${col(i + 3)}${last})*12"
                                  for i in range(k)]])
    tg.append(["sector", *[sectors.get(x, "UNKNOWN") for x in symbols]])
    w = _rng("TANGENCY", 2, k + 1, 2)
    tg.append(["exp_excess", f"=SUMPRODUCT({w},{_rng('TANGENCY', 2, k + 1, 3)})"])
    tg.append(["sigma", f"=SQRT(SUMPRODUCT(MMULT({w},{cov_all}),{w}))"])
    tg.append(["sharpe", "=B5/B6"])
    tg.append(["sum_w", f"=SUM({w})"])
    secs = sorted(set(tg.cell(4, c).value for c in range(2, k + 2)))
    for sec in secs:
        tg.append([f"sector_{sec}", f'=SUMIF({_rng("TANGENCY", 2, k + 1, 4)},"{sec}",{w})'])
    tg.append(["SOLVER: maximise B7 by changing B2:{0}2; B8=1; B2:{0}2>=0; B2:{0}2<={1}; "
               "every sector_ cell <= {2}; GRG Nonlinear.".format(col(k + 1), lim.max_stock,
                                                                    lim.max_sector)])
    recon += [("tangency_sigma", "=TANGENCY!B6"), ("tangency_sharpe", "=TANGENCY!B7")]
    recon += [(f"w_{x}", f"=TANGENCY!{col(i + 2)}2") for i, x in enumerate(symbols)]
    # CAL: y* = E/(A σ²) on excess returns, capped to [0, 1].
    ca = wb.create_sheet("CAL")
    ca.append(["A", "y_star", "exp_excess", "sigma"])
    for r, a in enumerate(A_CLIENTS, start=2):
        ca.append([a, f"=MAX(0,MIN(1,TANGENCY!B5/(A{r}*TANGENCY!B6^2)))",
                   f"=B{r}*TANGENCY!B5", f"=B{r}*TANGENCY!B6"])
        recon.append((f"ystar_{a}", f"=CAL!B{r}"))
    # BL: Π = λΣw; Idzorek Ω; posterior via a 2×2 MINVERSE.
    bl = wb.create_sheet("BL")
    P, Q = views_to_pq(VIEWS, symbols)
    bl.append(["w_mkt", *[float(w_mkt.get(x, 0.0)) for x in symbols]])  # row 1
    bl.append(["lambda", lam, "tau", tau])  # row 2
    bl.append(["pi", *[f"=$B$2*SUMPRODUCT({cov_row(i)},{_rng('BL', 2, k + 1, 1)})"
                       for i in range(k)]])  # row 3
    for v in range(2):  # rows 4,5: P
        bl.append([f"P{v + 1}", *map(float, P[v])])
    bl.append(["Q", *map(float, Q)])  # row 6
    bl.append(["conf", *[x.confidence for x in VIEWS]])  # row 7
    prow = lambda v: _rng("BL", 2, k + 1, 4 + v)  # noqa: E731
    pss = lambda a, b: f"SUMPRODUCT(MMULT({prow(a)},{cov_all}),{prow(b)})"  # noqa: E731
    bl.append(["omega", *[f"=$D$2*(1-{col(v + 2)}7)/{col(v + 2)}7*{pss(v, v)}"
                          for v in range(2)]])  # row 8
    bl.append(["M_row1", f"=$D$2*{pss(0, 0)}+B8", f"=$D$2*{pss(0, 1)}"])  # row 9
    bl.append(["M_row2", f"=$D$2*{pss(1, 0)}", f"=$D$2*{pss(1, 1)}+C8"])  # row 10
    bl.append(["d", *[f"={col(v + 2)}6-SUMPRODUCT({prow(v)},{_rng('BL', 2, k + 1, 3)})"
                      for v in range(2)]])  # row 11
    z = [f"=INDEX(MINVERSE($B$9:$C$10),{v + 1},1)*$B$11+INDEX(MINVERSE($B$9:$C$10),{v + 1},2)"
         "*$C$11" for v in range(2)]
    bl.append(["z", *z])  # row 12
    bl.append(["Pt_z", *[f"={col(i + 2)}4*$B$12+{col(i + 2)}5*$C$12" for i in range(k)]])  # 13
    bl.append(["posterior", *[f"={col(i + 2)}3+$D$2*SUMPRODUCT({cov_row(i)},"
                              f"{_rng('BL', 2, k + 1, 13)})" for i in range(k)]])  # row 14
    recon += [(f"bl_{x}", f"=BL!{col(i + 2)}14") for i, x in enumerate(symbols)]
    # PERF: B vs A monthly returns after costs.
    if perf is not None:
        pf = wb.create_sheet("PERF")
        pf.append(["month_end", "r_B", "r_A", "rf", "ex_B", "ex_A"])
        for i, r in enumerate(perf.itertuples(), start=2):
            pf.append([r.month_end.date(), r.r_B, r.r_A, r.rf, f"=B{i}-D{i}", f"=C{i}-D{i}"])
        n = len(perf) + 1
        ex, exm = f"PERF!$E$2:$E${n}", f"PERF!$F$2:$F${n}"
        recon += [("perf_sharpe", f"=AVERAGE({ex})*12/(_xlfn.STDEV.S({ex})*SQRT(12))"),
                  ("perf_treynor", f"=AVERAGE({ex})*12/SLOPE({ex},{exm})"),
                  ("perf_jensen", f"=INTERCEPT({ex},{exm})*12")]
    return recon


def python_reference(wide: pd.DataFrame, sectors: pd.Series, w_mkt: pd.Series, lam: float,
                     perf: pd.DataFrame | None, limits=None) -> dict[str, float]:
    s = get_settings()
    cov = sample_cov(wide)
    mu = wide.mean() * 12
    t = tangency(mu, cov, 0.0, sectors, limits or s.limits)
    out = {"tangency_sigma": t.sigma, "tangency_sharpe": t.sharpe}
    out |= {f"w_{x}": float(v) for x, v in t.weights.items()}
    cal = cal_allocations(t, 0.0, A_CLIENTS).set_index("A")
    out |= {f"ystar_{a}": float(cal.loc[a, "y_star"]) for a in A_CLIENTS}
    syms = list(wide.columns)
    pi = implied_returns(cov, w_mkt.reindex(syms).fillna(0.0), lam)
    P, Q = views_to_pq(VIEWS, syms)
    post = bl_posterior(pi, cov, P, Q, idzorek_omega(VIEWS, cov, pi, s.tau), s.tau)
    out |= {f"bl_{x}": float(v) for x, v in post.items()}
    if perf is not None:
        m = measures(perf["r_B"], perf["r_A"], perf["rf"])
        out |= {"perf_sharpe": m["sharpe"], "perf_treynor": m["treynor"],
                "perf_jensen": m["jensen_alpha"]}
    return out


TOLS = {"tangency_sigma": 0.001, "tangency_sharpe": 0.001, "w_": 0.005, "ystar_": 0.001,
        "bl_": 1e-4, "perf_": 0.001}


def tol_for(key: str) -> float:
    return next(v for k, v in TOLS.items() if key.startswith(k))


__all__ = ["add_parts", "python_reference", "tol_for", "np"]
