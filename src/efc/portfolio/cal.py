"""Capital allocation line: optimal risky share y* = (E − rf) / (A σ²) for each client."""

import pandas as pd


def cal_allocations(port, rf: float, A=(2, 4, 8), cap_y: float = 1.0) -> pd.DataFrame:
    rows = []
    for a in A:
        y = (port.exp_ret - rf) / (a * port.sigma ** 2)
        y = min(max(y, 0.0), cap_y)
        rows.append({"A": a, "y_star": y, "exp_ret": rf + y * (port.exp_ret - rf),
                     "sigma": y * port.sigma})
    return pd.DataFrame(rows)
