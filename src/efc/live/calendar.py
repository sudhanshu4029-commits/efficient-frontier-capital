"""NSE trading calendar: weekdays minus the holidays in config/nse_holidays.yaml."""

from datetime import date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

import yaml

from efc.config import CONFIG_DIR

MARKET_CLOSE = time(15, 30)
IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> datetime:
    """Naive IST clock time: every live timestamp in the database uses it."""
    return datetime.now(IST).replace(tzinfo=None)


@cache
def nse_holidays() -> frozenset[date]:
    path = CONFIG_DIR / "nse_holidays.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return frozenset(date.fromisoformat(str(d)) for days in (raw or {}).values() for d in days)


def is_trading_day(d: date, holidays=None) -> bool:
    hol = nse_holidays() if holidays is None else holidays
    return d.weekday() < 5 and d not in hol


def last_trading_day(d: date, holidays=None, include: bool = True) -> date:
    x = d if include else d - timedelta(days=1)
    while not is_trading_day(x, holidays):
        x -= timedelta(days=1)
    return x


def expected_close(run_ts: datetime, holidays=None) -> date:
    """The last session that has finished at run_ts (IST)."""
    d = run_ts.date()
    today_closed = is_trading_day(d, holidays) and run_ts.time() >= MARKET_CLOSE
    return d if today_closed else last_trading_day(d, holidays, include=False)


def _first_open(d: date, holidays=None) -> date:
    while not is_trading_day(d, holidays):
        d += timedelta(days=1)
    return d


def committee_day(d: date, holidays=None) -> date:
    """The first trading day of d's week (a Monday holiday moves the committee to Tuesday)."""
    return _first_open(d - timedelta(days=d.weekday()), holidays)


def first_trading_day(d: date, holidays=None) -> date:
    """The first trading day of d's month."""
    return _first_open(d.replace(day=1), holidays)
