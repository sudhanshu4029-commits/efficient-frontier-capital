"""Indian equity delivery costs per trade (rates in config/settings.yaml, dated)."""

from typing import Literal

from efc.config import CostRates

__all__ = ["CostRates", "cost_inr"]


def cost_inr(side: Literal["buy", "sell"], value_inr: float, rates: CostRates) -> float:
    v = abs(value_inr)
    brokerage = rates.brokerage_pct * v
    exch = rates.exchange_pct * v
    sebi = rates.sebi_pct * v
    gst = rates.gst_pct * (brokerage + exch + sebi)
    stt = rates.stt_pct * v
    stamp = rates.stamp_buy_pct * v if side == "buy" else 0.0
    dp = rates.dp_sell_inr if side == "sell" and v > 0 else 0.0
    slip = rates.slippage_bps / 10_000 * v
    return brokerage + exch + sebi + gst + stt + stamp + dp + slip
