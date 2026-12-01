"""Four-factor attribution of a book's excess returns."""

import pandas as pd

from efc.quant.factor_model import FFResult, four_factor


def attribution(r_p_excess: pd.Series, factors: pd.DataFrame) -> FFResult:
    return four_factor(r_p_excess, factors)
