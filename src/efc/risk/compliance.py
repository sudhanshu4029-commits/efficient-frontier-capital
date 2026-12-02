"""Compliance desk: restricted names, public sources only, and a complete audit trail. A breach is a
veto: the book does not trade this cycle."""

from datetime import date

import pandas as pd
import yaml

from efc.config import CONFIG_DIR
from efc.risk.limits import LimitReport
from efc.views.schema import View

PRIOR_STEPS = ("REFRESH", "CONSTRUCT", "RISK")


def restricted() -> dict[str, str]:
    """Symbol → reason. A plain list of symbols works too. Read fresh, so an edit counts at once."""
    raw = yaml.safe_load((CONFIG_DIR / "restricted.yaml").read_text(encoding="utf-8")) or {}
    names = raw.get("restricted") or {}
    if isinstance(names, list):
        names = dict.fromkeys(names, "listed")
    return {str(k).strip().upper(): str(v) for k, v in names.items()}


def compliance_check(
    con, cycle_date: date, book: str, target: pd.Series, views: list[View]
) -> LimitReport:
    out = [f"restricted: {s} ({r})" for s, r in restricted().items() if target.get(s, 0.0) > 0]
    out += [
        f"view {v.id} has no public source"
        for v in views
        if v.source_type != "quant"
        and not any(s.url.startswith(("http://", "https://")) for s in v.sources)
    ]
    done = {
        r[0]
        for r in con.execute(
            "select step from audit_log where cycle_date = ? and inputs->>'$.book' = ?",
            [cycle_date, book],
        ).fetchall()
    }
    out += [f"no audit row for {s}" for s in PRIOR_STEPS if f"cycle:{s}" not in done]
    return LimitReport(passed=not out, breaches=out)
