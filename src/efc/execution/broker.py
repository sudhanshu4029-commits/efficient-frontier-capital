"""Paper broker: whole shares on notional NAV, fills at the next available open, Indian costs.
Never places a real order."""

import math
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time

import pandas as pd

from efc import audit
from efc.config import get_settings
from efc.execution.costs import cost_inr
from efc.execution.marking import coverage, mark_book, quoted_factor, unexplained_jumps
from efc.risk.limits import check_limits

MARKET_OPEN = time(9, 15)


@dataclass
class Trade:
    book: str
    order_id: str
    fill_date: date
    symbol: str
    side: str
    qty: int
    price: float
    value_inr: float
    cost_inr: float


def fill_date(con, decision_ts: datetime) -> date | None:
    """First trading day whose open is after decision_ts. A date with prices for under half of the
    names is a stray row on a holiday, not a session."""
    op = ">=" if decision_ts.time() < MARKET_OPEN else ">"
    rows = con.execute(f"select distinct date from prices_daily where date {op} ? order by 1 "
                       "limit 15", [decision_ts.date()]).fetchall()
    return next((d for (d,) in rows if coverage(con, d) >= 0.5), None)


def book_state(con, book: str, settings) -> tuple[pd.Series, float]:
    """Latest positions (qty by symbol) and cash; a new book starts as all cash = NAV."""
    last = con.execute("select max(date) from cash where book = ?", [book]).fetchall()[0][0]
    if last is None:
        return pd.Series(dtype="int64"), float(settings.nav_inr)
    cash = con.execute("select cash_inr from cash where book = ? and date = ? "
                       "order by as_of desc limit 1", [book, last]).fetchall()[0][0]
    pos = con.execute("select symbol, qty from positions where book = ? and date = ? and qty > 0",
                      [book, last]).df()
    return pos.set_index("symbol")["qty"].astype("int64"), float(cash)


def rebalance(con, book: str, target: pd.Series, decision_ts: datetime, *, betas: pd.Series,
              sectors: pd.Series, adv: pd.Series, settings=None, waived=()) -> list[Trade]:
    s = settings or get_settings()
    rep = check_limits(target, betas, sectors, adv, s, waived=waived)
    if not rep.passed:
        audit.log(con, "rebalance", decision_ts.date(), {"book": book},
                  {"breaches": rep.breaches}, "vetoed")
        return []
    fd = fill_date(con, decision_ts)
    if fd is None:
        audit.log(con, "rebalance", decision_ts.date(), {"book": book}, {}, "no_fill_date")
        return []
    px = con.execute("select symbol, open, close from prices_daily where date = ?", [fd]).df()
    px = px.dropna(subset=["open", "close"]).set_index("symbol")
    f = quoted_factor(con, fd)
    px = px.mul(f.reindex(px.index).fillna(1.0), axis=0)  # prices as quoted on the fill day
    jumps = unexplained_jumps(con, fd, {*book_state(con, book, s)[0].index, *target.index})
    if jumps:
        raise LookupError("; ".join(jumps))
    mark_book(con, book, fd)  # splits and dividends up to the fill day happen before the trades
    qty, cash = book_state(con, book, s)
    wanted = set(target[target > 0].index)
    missing = sorted((set(qty.index) | wanted) - set(px.index))
    frozen: dict[str, float] = {}  # held names with no price: keep qty, value at last close
    for x in missing:
        if x in qty.index:
            last = con.execute("select close from prices_daily where symbol = ? and date <= ? "
                               "and close is not null order by date desc limit 1",
                               [x, fd]).fetchall()
            if not last:
                raise LookupError(f"book {book} holds {x} but has no price for it")
            frozen[x] = float(last[0][0]) * float(f.get(x, 1.0))
    if missing:
        audit.log(con, "rebalance", decision_ts.date(), {"book": book},
                  {"no_price_on_fill_date": missing, "kept_at_last_close": sorted(frozen)},
                  "warning")
    syms = sorted((set(qty.index) | wanted) - set(missing))
    for x, p in frozen.items():
        px.loc[x, ["open", "close"]] = [p, p]
    nav_open = cash + float(sum(qty.get(x, 0) * px.at[x, "open"] for x in qty.index))
    target = target.drop(index=[x for x in missing if x in target.index])
    # Frozen holdings cannot be sold, so their value cannot fund purchases.
    free = nav_open - sum(int(qty[x]) * p for x, p in frozen.items())
    total = float(target.sum()) * nav_open
    investable = nav_open * min(1.0, free / total if total > 0 else 1.0) * (1 - s.cash_buffer)
    want = {x: math.floor(float(target.get(x, 0.0)) * investable / px.at[x, "open"])
            for x in syms}
    now = datetime.now()
    trades: list[Trade] = []
    for side in ("sell", "buy"):  # sells first, so buys are funded
        for x in syms:
            delta = want[x] - int(qty.get(x, 0))
            if (side == "sell" and delta >= 0) or (side == "buy" and delta <= 0):
                continue
            n = abs(delta)
            price = float(px.at[x, "open"])
            value = n * price
            c = cost_inr(side, value, s.costs)
            cash += (value if side == "sell" else -value) - c
            oid = uuid.uuid4().hex[:12]
            con.execute("insert into orders values (?, ?, ?, ?, ?, ?, ?)",
                        [book, oid, decision_ts, x, side, n, now])
            con.execute("insert into trades values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [book, oid, fd, x, side, n, price, value, c, now])
            trades.append(Trade(book, oid, fd, x, side, n, price, value, c))
    held = {x: want[x] for x in syms if want[x] > 0}
    held |= {x: int(qty[x]) for x in frozen}
    con.execute("delete from positions where book = ? and date = ?", [book, fd])
    for x, n in held.items():
        p = float(px.at[x, "close"])
        con.execute("insert into positions values (?, ?, ?, ?, ?, ?, ?)",
                    [book, fd, x, n, p, n * p, now])
    nav = cash + sum(n * float(px.at[x, "close"]) for x, n in held.items())
    con.execute("delete from cash where book = ? and date = ?", [book, fd])
    con.execute("insert into cash values (?, ?, ?, ?)", [book, fd, cash, now])
    con.execute("delete from nav where book = ? and date = ?", [book, fd])
    con.execute("insert into nav values (?, ?, ?, ?)", [book, fd, nav, now])
    con.execute("insert into weights select ?, ?, symbol, weight, 'target', ? from "
                "(select unnest(?::VARCHAR[]) symbol, unnest(?::DOUBLE[]) weight)",
                [book, decision_ts, now, list(target.index), [float(v) for v in target.values]])
    audit.log(con, "rebalance", decision_ts.date(), {"book": book, "fill_date": str(fd)},
              {"trades": len(trades), "cash": cash, "nav": nav}, "traded")
    return trades
