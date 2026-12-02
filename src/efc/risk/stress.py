"""Stress tests on current weights: past crises replayed, and a shock to the largest sector."""

from functools import cache

import pandas as pd
import yaml

from efc.config import CONFIG_DIR


@cache
def scenarios() -> dict[str, dict]:
    return yaml.safe_load((CONFIG_DIR / "stress.yaml").read_text(encoding="utf-8"))


def stress(
    weights: pd.Series,
    con,
    scenario: str,
    config: dict | None = None,
    betas: pd.Series | None = None,
) -> float:
    """Return of the weights in the scenario. A holding not yet listed then is given its beta (1 if
    unknown) times the index's move."""
    cfg = (config or scenarios())[scenario]
    if "largest_sector" in cfg:
        sec = pd.Series(dict(con.execute("select symbol, sector from universe").fetchall()))
        by = weights.groupby(sec.reindex(weights.index).fillna("UNKNOWN")).sum()
        return float(by.max() * cfg["largest_sector"])
    a, b = cfg["start"], cfg["end"]
    px = con.execute(
        "select symbol, first(adj_close order by date) p0, last(adj_close order by date) p1, "
        "min(date) d0 from prices_daily where date between ? and ? group by symbol",
        [a, b],
    ).df()
    start = px["d0"].min()
    px = px[px["d0"] == start].set_index("symbol")  # traded from the first day of the window
    own = px["p1"] / px["p0"] - 1
    lv = con.execute(
        "select first(level order by date), last(level order by date) from benchmark_daily "
        "where date between ? and ?",
        [a, b],
    ).fetchall()[0]
    market = lv[1] / lv[0] - 1 if lv[0] else float("nan")
    beta = (betas if betas is not None else pd.Series(dtype=float)).reindex(weights.index).fillna(1)
    moves = own.reindex(weights.index).fillna(beta * market)
    return float(weights @ moves)
