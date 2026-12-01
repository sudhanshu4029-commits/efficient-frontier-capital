"""Constrained optimiser with the v1 limits.

Objective: maximise μ'w − (λ/2)·w'Σw (mean-variance utility).
Hard constraints: fully invested, long-only, stock cap, sector cap, liquidity (position ≤
max_adv_frac × 20-day average traded value at notional NAV), 20–30 names.
Soft constraints, relaxed in this order only if the problem is infeasible: tracking error,
beta band, turnover. Still infeasible → hold the previous weights. Never raises.

Name count: pre-screen the top 40 by μ, plus the top 40 benchmark weights (keeps the
tracking-error budget reachable) and current holdings, solve, keep names with weight
≥ min_weight (top 30 if more; best next names to reach 20), re-solve on that set with a floor.
"""

from dataclasses import dataclass, field

import cvxpy as cp
import numpy as np
import pandas as pd

from efc.portfolio.constraints import sector_matrix

RELAX_ORDER = ["tracking_error", "beta_band", "turnover"]
PRESCREEN = 40


@dataclass
class OptResult:
    weights: pd.Series
    status: str  # "optimal" | "relaxed" | "held"
    relaxations: list[str] = field(default_factory=list)


def _solve(assets, mu, cov, betas, sectors, w_bench, w_prev, cap_liq, lim, lam, drop, floor):
    n = len(assets)
    allx = cov.index
    pos = np.array([allx.get_loc(a) for a in assets])
    w = cp.Variable(n)
    S, _ = sector_matrix(pd.Index(assets), sectors)
    cons = [cp.sum(w) == 1, w >= floor, w <= np.minimum(lim.max_stock, cap_liq),
            S @ w <= lim.max_sector]
    covm = cp.psd_wrap(cov.values)
    full = np.zeros((len(allx), n))
    full[pos, np.arange(n)] = 1.0  # maps the candidate vector into the full asset vector
    wf = full @ w
    if "tracking_error" not in drop:
        d = wf - w_bench.values
        cons.append(cp.quad_form(d, covm) <= lim.max_te ** 2)
    if "beta_band" not in drop:
        b = betas.reindex(assets).fillna(1.0).values
        cons += [b @ w >= lim.beta_min, b @ w <= lim.beta_max]
    if w_prev is not None and "turnover" not in drop:
        cons.append(0.5 * cp.norm1(wf - w_prev.values) <= lim.max_turnover)
    obj = cp.Maximize(mu.reindex(assets).values @ w
                      - lam / 2 * cp.quad_form(w, cp.psd_wrap(cov.loc[assets, assets].values)))
    prob = cp.Problem(obj, cons)
    try:
        prob.solve()
    except cp.SolverError:
        return None
    if prob.status not in ("optimal", "optimal_inaccurate") or w.value is None:
        return None
    return pd.Series(np.clip(w.value, 0, None), index=assets)


def optimise(mu, cov, betas, sectors, w_bench, w_prev, adv_inr, settings,
             lam: float = 2.5) -> OptResult:
    lim = settings.limits
    allx = cov.index
    wb = w_bench.reindex(allx).fillna(0.0)
    wb = wb / wb.sum()
    wp = None
    if w_prev is not None and float(w_prev.sum()) > 0:
        wp = w_prev.reindex(allx).fillna(0.0)
    held = OptResult(w_prev.copy() if w_prev is not None else pd.Series(dtype=float), "held",
                     list(RELAX_ORDER))
    cap_liq_all = (lim.max_adv_frac * adv_inr.reindex(allx).fillna(0.0) / settings.nav_inr)

    floor = min(lim.min_weight / 2, 1.0 / lim.max_names)
    ok = cap_liq_all.index[cap_liq_all >= floor]  # names that can hold the floor weight
    candidates = list(mu.reindex(ok).dropna().sort_values(ascending=False).index[:PRESCREEN])
    candidates += [a for a in wb.reindex(ok).sort_values(ascending=False).index[:PRESCREEN]
                   if a not in candidates and wb[a] > 0]
    if wp is not None:
        candidates += [a for a in wp[wp > 0].index if a not in candidates and a in ok]
    if len(candidates) < lim.min_names:
        return held
    drop: list[str] = []
    for step in [None, *RELAX_ORDER]:
        if step is not None:
            drop.append(step)
        args = (mu, cov, betas, sectors, wb, wp)
        first = _solve(candidates, *args, cap_liq_all.reindex(candidates).values, lim, lam,
                       drop, 0.0)
        if first is None:
            continue
        ranked = first.sort_values(ascending=False)
        keep = list(ranked[ranked >= lim.min_weight].index[:lim.max_names])
        for a in ranked.index:
            if len(keep) >= lim.min_names:
                break
            if a not in keep:
                keep.append(a)
        final = _solve(keep, *args, cap_liq_all.reindex(keep).values, lim, lam, drop, floor)
        if final is None:
            continue
        final = final / final.sum()
        return OptResult(final.sort_index(), "relaxed" if drop else "optimal", list(drop))
    return held
