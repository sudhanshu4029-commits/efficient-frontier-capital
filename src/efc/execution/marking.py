"""Daily marks of a paper book: splits and bonuses change share counts, dividends go to cash on
the ex-date (gross of tax), and every complete session gets a NAV.

Yahoo restates past prices to today's share basis after a split, so a price for day d is turned
back into the price actually quoted that day with every split dated after d."""

from datetime import date, datetime

import pandas as pd

LATE_DAYS = 30  # how late a dividend or split may appear in the data and still be applied
MIN_SESSION_COVERAGE = 0.95  # a session is complete when this share of recent names has a price


def quoted_factor(con, day: date) -> pd.Series:
    """Per symbol: product of splits after `day` (multiply a stored price by it)."""
    df = con.execute("select symbol, product(split) f from corporate_actions "
                     "where date > ? and split > 0 group by symbol", [day]).df()
    return df.set_index("symbol")["f"]


def unexplained_jumps(con, day: date, symbols) -> list[str]:
    """Names whose close moved > 35% on `day` with no recorded split and no review. It may be a
    bonus issue the source has not posted yet, so nothing is recorded or traded on it."""
    rows = con.execute("""
        with p as (select symbol, date, close, lag(close) over (partition by symbol order by date)
                   prev from prices_daily where date between ?::DATE - 14 and ?)
        select p.symbol, p.close / p.prev - 1 from p
        where p.date = ? and abs(p.close / p.prev - 1) > 0.35
          and not exists (select 1 from corporate_actions a where a.symbol = p.symbol
                          and a.date = p.date and a.split > 0)
          and not exists (select 1 from data_flags f where f.symbol = p.symbol and f.reviewed
                          and f.month_end = last_day(p.date))
        order by 1""", [day, day, day]).fetchall()
    return [f"{s} moved {m:+.0%} on {day} with no split recorded (check, then `efc data review`)"
            for s, m in rows if s in set(symbols)]


def coverage(con, day: date) -> float:
    """Share of the names priced around `day` that have a price on it."""
    n, total = con.execute("""
        select count(distinct case when date = ? then symbol end), count(distinct symbol)
        from prices_daily where date between ?::DATE - 14 and ?::DATE + 14
          and symbol not in (select symbol from past_universe)
    """, [day, day, day]).fetchall()[0]
    return n / total if total else 0.0


def session_complete(con, day: date) -> bool:
    return coverage(con, day) >= MIN_SESSION_COVERAGE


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
        if unexplained_jumps(con, d, qty):
            break  # later days wait too; the caller reports why
        for ex, sym, div, split in con.execute("""
                select a.date, a.symbol, a.dividend, a.split from corporate_actions a
                where a.date <= ? and a.date > ?::DATE - ? and a.date > (
                    select min(date) from cash where book = ?)
                  and not exists (select 1 from book_actions b where b.book = ?
                                  and b.symbol = a.symbol and b.ex_date = a.date)
                order by a.date""", [d, d, LATE_DAYS, book, book]).fetchall():
            # Entitlement is the holding at the last mark before the ex-date, so an action the data
            # source reports a few days late is still applied, once.
            held = con.execute("select qty from positions where book = ? and symbol = ? and date = "
                               "(select max(date) from cash where book = ? and date < ?)",
                               [book, sym, book, ex]).fetchall()
            if not held:
                continue
            cash += held[0][0] * div * quoted_factor(con, ex).get(sym, 1.0)
            if split > 0 and sym in qty:
                # Only shares held before the ex-date multiply; later trades were on the new basis.
                qty[sym] += int(held[0][0] * split + 1e-9) - held[0][0]
            con.execute("insert into book_actions values (?, ?, ?, ?, ?)",
                        [book, ex, sym, d, datetime.now()])
        px = con.execute("select symbol, last(close order by date) from prices_daily where "
                         "date <= ? and close is not null group by symbol", [d]).df()
        px = px.set_index("symbol").iloc[:, 0]
        lost = sorted(set(qty) - set(px.index))
        if lost:
            raise LookupError(f"book {book} holds {', '.join(lost)} but has no price for it")
        f, now, nav = quoted_factor(con, d), datetime.now(), cash
        for sym, q in qty.items():
            p = float(px[sym]) * float(f.get(sym, 1.0))
            nav += q * p
            con.execute("insert into positions values (?, ?, ?, ?, ?, ?, ?)",
                        [book, d, sym, q, p, q * p, now])
        con.execute("insert into cash values (?, ?, ?, ?)", [book, d, cash, now])
        con.execute("insert into nav values (?, ?, ?, ?)", [book, d, nav, now])
        last, n = d, n + 1
    return n
