"""Point-in-time Nifty 100 membership, rebuilt backwards from today's list and index changes.

A member on date d satisfies from_date <= d < to_date (to_date NULL = still a member).
Without a changes file the mode is `current_only` (survivorship bias, see README Limitations).
"""

from datetime import date, datetime, timedelta

import pandas as pd

START = date(2011, 1, 1)


def _intervals(
    current: set[str], changes: pd.DataFrame, start: date
) -> tuple[list[tuple[str, date, date | None]], list[str]]:
    """Walk back from today's list. `still[s]` is when the stay now being traced ended (None = it
    has not). A change that contradicts the list means a release is missing: it is bridged at the
    next known review and reported."""
    still: dict[str, date | None] = dict.fromkeys(current)
    done, gaps = [], []
    dates = sorted({pd.Timestamp(d).date() for d in changes["date"]})
    later = dict(zip(dates, [*dates[1:], None], strict=True))
    ordered = changes.assign(date=[pd.Timestamp(d).date() for d in changes["date"]])
    for c in ordered.sort_values(["date", "action"], ascending=[False, False]).itertuples():
        if c.action == "include":
            if c.symbol not in still:
                gaps.append(f"{c.symbol} joined {c.date} and its exit is missing")
                # With no later review, today's list decides: it left before the last few sessions.
                still[c.symbol] = later[c.date] or date.today() - timedelta(days=7)
            done.append((c.symbol, c.date, still.pop(c.symbol)))
        elif c.action == "exclude":
            if c.symbol in still:
                gaps.append(f"{c.symbol} left {c.date} and its return is missing")
                done.append((c.symbol, later[c.date] or c.date, still.pop(c.symbol)))
            still[c.symbol] = c.date
        else:
            raise ValueError(f"unknown action {c.action}")
    done += [(s, start, end) for s, end in still.items()]
    return sorted((s, a, b) for s, a, b in done if b is None or a < b), gaps


def build_membership(con, current: pd.DataFrame, changes: pd.DataFrame | None, start: date = START,
                     renames: dict[str, str] | None = None, return_gaps: bool = False):
    """current: [symbol]; changes: [date, symbol, action in {include, exclude}]; renames: old symbol
    → today's. A name may leave and return. Returns the mode, or the list of gaps if asked."""
    now, gaps = datetime.now(), []
    if changes is not None and len(changes):
        mode = "point_in_time"
        changes = changes.assign(symbol=changes["symbol"].replace(renames or {}))
        rows, gaps = _intervals(set(current["symbol"]), changes, start)
    else:
        mode = "current_only"
        rows = [(s, start, None) for s in sorted(current["symbol"])]
    con.execute("delete from membership")
    con.executemany("insert into membership values (?, ?, ?, ?, ?)",
                    [[s, f, t, mode, now] for s, f, t in rows])
    con.execute("delete from decisions where key = 'membership_mode'")
    con.execute("insert into decisions values (?, 'membership_mode', ?, ?, ?)",
                [date.today(), mode, f"set by build_membership; {len(gaps)} gaps bridged", now])
    return gaps if return_gaps else mode


def members_on(d: date, con) -> list[str]:
    return [r[0] for r in con.execute(
        "select distinct symbol from membership where from_date <= ? "
        "and (to_date is null or ? < to_date)"
        " order by symbol", [d, d]).fetchall()]


def membership_mode(con) -> str:
    row = con.execute("select value from decisions where key = 'membership_mode' "
                      "order by as_of desc limit 1").fetchone()
    return row[0] if row else "current_only"
