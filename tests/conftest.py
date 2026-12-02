"""Synthetic raw-data folder shared by data tests. No network."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

FIX = Path(__file__).parent / "fixtures"
SYMS = ["TCS", "INFY", "WIPRO", "HINDUNILVR", "ITC"]
SHARES = {"TCS": 3.6e9, "INFY": 4.1e9, "WIPRO": 5.2e9, "HINDUNILVR": 2.3e9, "ITC": 12.4e9}


def make_raw(root: Path, day: str = "2026-11-30", months: int = 72, seed: int = 7) -> Path:
    rng = np.random.default_rng(seed)
    raw = root / "raw"
    (raw / "nifty100" / day).mkdir(parents=True)
    (FIX / "nifty100_sample.csv").read_bytes()
    pd.read_csv(FIX / "nifty100_sample.csv").query("Symbol in @SYMS").to_csv(
        raw / "nifty100" / day / "ind_nifty100list.csv", index=False)
    dates = pd.bdate_range("2020-01-01", periods=months * 21)
    frames, caps = [], {}
    for s in SYMS:
        p = 100 * np.cumprod(1 + rng.normal(0.0004, 0.015, len(dates)))
        frames.append(pd.DataFrame({"date": dates, "ticker": s, "open": p * 0.999, "close": p,
                                    "adj_close": p, "volume": 1e6}))
        caps[s] = SHARES[s]
    daily = pd.concat(frames, ignore_index=True)
    (raw / "prices" / day).mkdir(parents=True)
    daily.to_parquet(raw / "prices" / day / "prices.parquet", index=False)
    # Benchmark TRI = cap-weighted (buy-and-hold) panel, daily.
    piv = daily.pivot(index="date", columns="ticker", values="adj_close")
    mcap = piv * pd.Series(caps)
    tri = 1000 * mcap.sum(axis=1) / mcap.sum(axis=1).iloc[0]
    (raw / "benchmark" / day).mkdir(parents=True)
    pd.DataFrame({"Index Name": "NIFTY 100", "Date": tri.index.strftime("%d %b %Y"),
                  "TotalReturnsIndex": tri.values}).to_csv(raw / "benchmark" / day / "tri.csv",
                                                          index=False)
    # IIMA factors in percent, YYYY-MM labels.
    me = pd.period_range("2020-01", periods=months, freq="M")
    f = pd.DataFrame({"Date": me.strftime("%Y-%m"), "SMB": rng.normal(0, 2, months),
                      "HML": rng.normal(0, 2, months), "WML": rng.normal(0, 2, months),
                      "MF": rng.normal(1, 4, months), "RF": 0.5})
    f.loc[0, "SMB"] = 1.25
    (raw / "iima" / day).mkdir(parents=True)
    f.to_csv(raw / "iima" / day / "FourFactors_Monthly.csv", index=False)
    pd.DataFrame({"symbol": list(caps), "shares": list(caps.values())}).to_csv(
        raw / "nifty100" / day / "shares.csv", index=False)
    return raw


@pytest.fixture
def raw_dir(tmp_path):
    return make_raw(tmp_path)


@pytest.fixture(autouse=True)
def _no_private_settings(monkeypatch, tmp_path):
    """Tests never read the real .env: it can force a provider, or send alerts to a real phone."""
    import efc.config

    monkeypatch.setattr(efc.config, "ENV_FILE", tmp_path / "no.env")
    for name in ("EFC_LLM_PROVIDER", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
