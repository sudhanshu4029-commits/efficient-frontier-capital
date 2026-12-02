"""Market-cap weights: latest shares outstanding × close on or before as_of, over members.

Bias: shares are today's count, so past weights ignore buybacks/issues (README Limitations)."""

from datetime import date, datetime

import pandas as pd

from efc.data.membership import members_on

METHOD = "latest_shares_x_historical_close"


def market_weights(con, as_of: date) -> pd.Series:
    members = members_on(as_of, con)
    df = con.execute("""
        with px as (select symbol, last(close order by date) close from prices_daily
                    where date <= ? group by symbol),
             sh as (select symbol, last(shares order by as_of) shares from shares_outstanding
                    group by symbol)
        select symbol, close * shares cap from px join sh using (symbol)
    """, [as_of]).df()
    df = df[df["symbol"].isin(members) & (df["cap"] > 0)]
    w = df.set_index("symbol")["cap"]
    w = w.sort_index()  # before the sum: the order of addition changes its last digit
    return (w / w.sum()).rename("w_mkt")


def note_method(con) -> None:
    """Record how market weights are made. Called by the data refresh, not by each calculation."""
    con.execute("delete from decisions where key = 'market_weights_method'")
    con.execute("insert into decisions values (?, 'market_weights_method', ?, ?, ?)",
                [date.today(), METHOD, "shares bias noted in README Limitations", datetime.now()])
