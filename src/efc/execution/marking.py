"""Daily marks of a paper book: splits and bonuses change share counts, dividends go to cash on
the ex-date (gross of tax), and every complete session gets a NAV.

Yahoo restates past prices to today's share basis after a split, so a price for day d is turned
back into the price actually quoted that day with every split dated after d."""

from datetime import date, datetime

import pandas as pd

MIN_SESSION_COVERAGE = 0.95  # a session is complete when this share of recent names has a price


def quoted_factor(con, day: date) -> pd.Series:
    """Per symbol: product of splits after `day` (multiply a stored price by it)."""
    df = con.execute("select symbol, product(split) f from corporate_actions "
                     "where date > ? and split > 0 group by symbol", [day]).df()
    return df.set_index("symbol")["f"]


def session_complete(con, day: date) -> bool:
    n, total = con.execute("""
        select count(distinct case when date = ? then symbol end), count(distinct symbol)
        from prices_daily where date between ?::DATE - 14 and ?::DATE + 14
    """, [day, day, day]).fetchall()[0]
    return total > 0 and n >= MIN_SESSION_COVERAGE * total


def mark_book(con, book: str, through: date) -> int:
    """Mark every complete session after the book's last mark, up to `through`. Idempotent."""
    last = con.execute("select max(date) from cash where book = ?", [book]).fetchall()[0][0]
    if last is None:
        return 0
    qty = dict(con.execute("select symbol, qty from positions where book = ? and date = ?",
                           [book, last]).fetchall())
    cash = float(con.execute("select cash_inr from cash where book = ? and date = ?",
                             [book, last]).fetchall()[0][0])
    days = [r[0] for r in con.execute("select distinct date from prices_daily where date > ? and "
                                      "date <= ? order by 1", [last, through]).fetchall()]
    n = 0
    for d in days:
        if not session_complete(con, d):
            continue
        for ex, sym, div, split in con.execute(
                "select date, symbol, dividend, split from corporate_actions where date > ? and "
                "date <= ? order by date", [last, d]).fetchall():
            if sym in qty:
                later = quoted_factor(con, ex).get(sym, 1.0)
                cash += qty[sym] * div * later
                if split > 0:
                    qty[sym] = int(qty[sym] * split + 1e-9)
        px = con.execute("select symbol, last(close order by date) from prices_daily where "
                         "date <= ? and close is not null group by symbol", [d]).df()
        px = px.set_index("symbol").iloc[:, 0]
        f, now, nav = quoted_factor(con, d), datetime.now(), cash
        for sym, q in qty.items():
            p = float(px.get(sym, 0.0)) * float(f.get(sym, 1.0))
            nav += q * p
            con.execute("insert into positions values (?, ?, ?, ?, ?, ?, ?)",
                        [book, d, sym, q, p, q * p, now])
        con.execute("insert into cash values (?, ?, ?, ?)", [book, d, cash, now])
        con.execute("insert into nav values (?, ?, ?, ?)", [book, d, nav, now])
        last, n = d, n + 1
    return n
