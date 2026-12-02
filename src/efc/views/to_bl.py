"""Views → Black–Litterman → book weights.

Units: Π is an annual excess return, a view's q covers its horizon, so q is annualised. An absolute
q is the return beyond what market risk alone would give, so its Black–Litterman value is Π + q. A
relative q is long minus short outright. (docs/decisions.md, view_units)"""

from datetime import date, datetime, timedelta

import pandas as pd

from efc import audit
from efc.portfolio.black_litterman import ViewSpec, bl_posterior, idzorek_omega, views_to_pq
from efc.portfolio.optimiser import OptResult, optimise
from efc.portfolio.strategy_b import BInputs, b_inputs, b_target
from efc.views.checks import check_view, merge_duplicates
from efc.views.momentum import momentum_views
from efc.views.schema import View
from efc.views.store import active_views

BOOK_SOURCES: dict[str, set[str]] = {
    "B": set(),
    "C": {"quant"},
    "D": {"ai"},
    "E": {"ai", "quant"},
    "H": {"human"},
    "HE": {"human", "ai", "quant"},
}


def to_viewspec(v: View) -> ViewSpec:
    return ViewSpec(kind=v.kind, long=v.long, short=v.short, q=v.q * 12 / v.horizon_months,
                    confidence=v.confidence)


def views_for_book(con, book: str, as_of: date, decision_ts: datetime) -> list[ViewSpec]:
    """The checked, merged views this book may use. `as_of` is the close the decision uses; the
    momentum view is computed from it. Stored views count if entered before the decision."""
    sources = BOOK_SOURCES[book]
    found = active_views(con, decision_ts, sources - {"quant"}) if sources - {"quant"} else []
    if "quant" in sources:
        close = datetime.combine(as_of, datetime.max.time()).replace(microsecond=0)
        found += momentum_views(con, min(close, decision_ts - timedelta(seconds=1)))
    kept = []
    for v in found:
        r = check_view(con, v, decision_ts)
        if r.ok:
            kept.append(r.adjusted)
        else:
            audit.log(con, "view_check", decision_ts.date(), {"book": book, "view": v.id},
                      {"reasons": r.reasons}, "rejected")
    return [to_viewspec(v) for v in merge_duplicates(kept)]


def book_mu(pi: pd.Series, cov: pd.DataFrame, specs: list[ViewSpec], tau: float) -> pd.Series:
    """Posterior returns. A view on a name outside the estimable universe is left out."""
    known = set(cov.index)
    specs = [s for s in specs if {*s.long, *s.short} <= known]
    if not specs:
        return pi
    P, Q = views_to_pq(specs, cov.index)
    absolute = [s.kind == "absolute" for s in specs]
    Q = Q + (P @ pi.reindex(cov.index).to_numpy()) * absolute
    return bl_posterior(pi, cov, P, Q, idzorek_omega(specs, cov, pi, tau), tau)


def book_target(con, book: str, as_of: date, decision_ts: datetime, w_prev: pd.Series | None,
                settings) -> tuple[OptResult, BInputs | None, list[ViewSpec]]:
    """Target weights for any book. Without views it is strategy B, through the same code."""
    specs = views_for_book(con, book, as_of, decision_ts)
    if not specs:
        return *b_target(con, as_of, w_prev, settings), []
    x = b_inputs(con, as_of, settings)
    if x is None:
        held = w_prev if w_prev is not None else pd.Series(dtype=float)
        return OptResult(held, "held", ["insufficient_universe"]), None, specs
    mu = book_mu(x.mu, x.cov, specs, settings.tau)
    r = optimise(mu, x.cov, x.betas, x.sectors, x.w_mkt, w_prev, x.adv, settings, lam=x.lam)
    return r, x, specs
