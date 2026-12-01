"""NSE trading calendar: weekdays minus the holidays in config/nse_holidays.yaml."""

from datetime import date, timedelta
from functools import cache

import yaml

from efc.config import CONFIG_DIR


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
