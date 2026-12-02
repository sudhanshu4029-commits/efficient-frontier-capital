"""The quant view: long the top tenth of the index by 12-1 momentum, short the bottom tenth."""

from datetime import datetime

from efc.data.membership import members_on
from efc.quant.momentum import momentum_12_1
from efc.views.schema import View

Q, CONFIDENCE, P_HIT, MIN_NAMES = 0.02, 0.30, 0.55, 20


def momentum_views(con, as_of: datetime, universe=None) -> list[View]:
    """Fresh each time it is asked for; nothing is stored, so it never decays. `universe`: names the
    book can estimate, so a recent listing can't take a place and then be unusable."""
    r = con.execute(
        """
        select r.month_end, r.symbol, r.ret from returns_monthly r where r.month_end <= ?
          and not exists (select 1 from data_flags d where d.symbol = r.symbol
                          and d.month_end = r.month_end and not d.reviewed)
    """,
        [as_of.date()],
    ).df()
    if r.empty:
        return []
    m = momentum_12_1(r, as_of.date())
    m = m[m.index.isin(members_on(as_of.date(), con))]
    if universe is not None:
        m = m[m.index.isin(universe)]
    if len(m) < MIN_NAMES:
        return []
    ranked = m.rename_axis("symbol").reset_index().sort_values(["mom_12_1", "symbol"])["symbol"]
    n = len(ranked) // 10
    return [
        View(
            id=f"mom_{as_of:%Y%m%d}",
            kind="relative",
            long=sorted(ranked.iloc[-n:]),
            short=sorted(ranked.iloc[:n]),
            q=Q,
            horizon_months=3,
            confidence=CONFIDENCE,
            p_hit=P_HIT,
            rationale="12-1 month price momentum, top against bottom tenth",
            as_of=as_of,
            source_type="quant",
            analyst="momentum_12_1",
        )
    ]
