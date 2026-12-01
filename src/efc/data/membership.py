"""Point-in-time Nifty 100 membership, rebuilt backwards from today's list and index changes.

A member on date d satisfies from_date <= d < to_date (to_date NULL = still a member).
Without a changes file the mode is `current_only` (survivorship bias, see README Limitations).
"""

from datetime import date, datetime

import pandas as pd

START = date(2011, 1, 1)


def build_membership(con, current: pd.DataFrame, changes: pd.DataFrame | None,
                     start: date = START) -> str:
    """current: [symbol]; changes: [date, symbol, action in {include, exclude}]."""
    now = datetime.now()
    rows: dict[str, list] = {s: [start, None] for s in current["symbol"]}
    mode = "current_only"
    if changes is not None and len(changes):
        mode = "point_in_time"
        for c in changes.sort_values("date", ascending=False).itertuples():
            d = pd.Timestamp(c.date).date()
            if c.action == "include":
                rows.setdefault(c.symbol, [start, None])[0] = d
            elif c.action == "exclude":
                rows[c.symbol] = [start, d]
            else:
                raise ValueError(f"unknown action {c.action}")
    con.execute("delete from membership")
    con.executemany("insert into membership values (?, ?, ?, ?, ?)",
                    [[s, f, t, mode, now] for s, (f, t) in sorted(rows.items())])
    con.execute("delete from decisions where key = 'membership_mode'")
    con.execute("insert into decisions values (?, 'membership_mode', ?, ?, ?)",
                [date.today(), mode, "set by build_membership", now])
    return mode


def members_on(d: date, con) -> list[str]:
    return [r[0] for r in con.execute(
        "select symbol from membership where from_date <= ? and (to_date is null or ? < to_date)"
        " order by symbol", [d, d]).fetchall()]


def membership_mode(con) -> str:
    row = con.execute("select value from decisions where key = 'membership_mode' "
                      "order by as_of desc limit 1").fetchone()
    return row[0] if row else "current_only"
