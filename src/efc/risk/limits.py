"""Hard limits. A failed check vetoes the trade. Waivers only for logged optimiser relaxations."""

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class LimitReport:
    passed: bool
    breaches: list[str] = field(default_factory=list)


def check_limits(weights: pd.Series, betas: pd.Series, sectors: pd.Series, adv: pd.Series,
                 settings, waived=()) -> LimitReport:
    lim, eps = settings.limits, 1e-6
    w = weights[weights.abs() > 1e-9]
    b: list[str] = []
    if abs(w.sum() - 1) > 1e-4:
        b.append(f"sum_weights={w.sum():.6f}")
    if (w < -eps).any():
        b.append("long_only: " + ",".join(w[w < -eps].index))
    over = w[w > lim.max_stock + eps]
    b += [f"max_stock {s}={v:.4f}" for s, v in over.items()]
    sec = w.groupby(sectors.reindex(w.index).fillna("UNKNOWN")).sum()
    b += [f"max_sector {s}={v:.4f}" for s, v in sec[sec > lim.max_sector + eps].items()]
    if not lim.min_names <= len(w) <= lim.max_names:
        b.append(f"names={len(w)}")
    if "beta_band" not in waived:
        beta = float(w @ betas.reindex(w.index).fillna(1.0))
        if not lim.beta_min - eps <= beta <= lim.beta_max + eps:
            b.append(f"beta_band={beta:.3f}")
    liq = w * settings.nav_inr > lim.max_adv_frac * adv.reindex(w.index).fillna(0.0) + 1.0
    b += [f"liquidity {s}" for s in w[liq].index]
    return LimitReport(passed=not b, breaches=b)
